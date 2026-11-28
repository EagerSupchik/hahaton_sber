"""Internal assessment integration and transaction regressions."""

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from app import prompts
from app.assessment_grading import grade_submission
from app.assessment_mode import AssessmentService
from app.assessment_tasks import Exercise, generate_exercises, _rational
from app.gigachat import ProviderError
from app.mastery import MasteryPolicy, task_key
from app.models import Session
from app.store import Conflict, NotFound


class Examiner:
    def __init__(self):
        self.calls = []
        self.confirmed = True
        self.failure = None

    def complete_json(self, prompt, context):
        self.calls.append((prompt, context))
        if self.failure:
            raise self.failure
        if prompt == prompts.ASSESS:
            text = context["student"]
            return {"quality": "correct", "reasoning_valid": True, "is_final": True,
                    "misconception": "", "demonstrated_step": "", "reasoning_quote": text,
                    "conclusion_quote": text}
        if prompt == prompts.VERIFY_COMPLETION:
            return {"confirmed": self.confirmed}
        raise AssertionError("Assessment must never call GUIDE")


class AssessmentModeTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = str(Path(scratch.name) / "assessment.sqlite")
        self.client = Examiner()
        self.service = AssessmentService(self.path, self.client)
        self.learner = "trusted-server-learner"
        self.session_tasks = [
            "Вычисли предел (x²−16)/(x−4) при x→4 без правила Лопиталя.",
            "Вычисли предел (x²−25)/(x−5) при x→5 без правила Лопиталя.",
            "Вычисли предел (√(1+x)−1)/x при x→0 без правила Лопиталя.",
        ]

    def record(self, i, **changes):
        session = Session(f"session-{i}", self.session_tasks[i], status="completed", hint_count=0, version=1)
        self.service.record_session(self.learner, replace(session, **changes))
        return session

    def start(self):
        for i in range(3):
            self.record(i)
        evidence = self.service.readiness(self.learner)["evidence_version"]
        return self.service.start(self.learner, evidence_version=evidence, request_id="start-001")

    def submit(self, state, text, key="submit-001", **changes):
        arguments = {"exercise_id": state["exercise"]["exercise_id"], "text": text,
                     "request_id": key, "expected_version": state["version"]}
        return self.service.submit(self.learner, state["assessment_id"], **(arguments | changes))

    def exercise(self, state):
        # Inspect the server-side fields to construct assertions for the randomly generated task.
        from contextlib import closing
        with closing(self.service._connect()) as db:
            record = self.service._load(db, self.learner, state["assessment_id"])
        return Exercise(**record["exercises"][state["question_index"] - 1])

    def test_insufficient_unique_verified_independent_evidence(self):
        self.record(0)
        self.record(1, hint_count=2)
        self.record(2, hint_count=None)
        ready = self.service.readiness(self.learner)
        self.assertFalse(ready["assessment_available"])
        self.assertIn("transfer_exercises", ready["reasons"])
        with self.assertRaises(Conflict):
            self.service.start(self.learner, evidence_version=ready["evidence_version"], request_id="start-001")

    def test_repeats_and_unknown_legacy_help_do_not_count_as_transfer(self):
        for i in range(3):
            self.record(i, task=self.session_tasks[0], hint_count=None)
        ready = self.service.readiness(self.learner)
        self.assertEqual(ready["completed_exercises"], 1)
        self.assertEqual(ready["unassisted_exercises"], 0)
        self.assertEqual(ready["transfer_exercises"], 0)

    def test_recurring_errors_and_readiness_version(self):
        self.record(0)
        self.record(1)
        self.record(2)
        original = self.service.readiness(self.learner)
        self.assertTrue(original["assessment_available"])
        self.record(2, status="active", version=2, mistakes=["ошибка подстановки", "неопределенность"])
        ready = self.service.readiness(self.learner)
        self.assertFalse(ready["assessment_available"])
        self.assertIn("recurring_errors", ready["reasons"])
        with self.assertRaises(Conflict):
            self.service.start(self.learner, evidence_version=original["evidence_version"], request_id="start-001")

    def test_new_tasks_levels_sources_and_idempotent_start(self):
        state = self.start()
        self.assertEqual(state["question_count"], 3)
        snapshot = state
        used = {task_key(task) for task in self.session_tasks}
        for i in range(1, 4):
            self.assertIn(snapshot["exercise"]["topic"], {"rational", "radical"})
            self.assertEqual(snapshot["exercise"]["difficulty"], i)
            signature = task_key(snapshot["exercise"]["task"])
            self.assertNotIn(signature, used)
            used.add(signature)
            self.assertNotIn('"answer"', json.dumps(snapshot))
            self.assertNotIn('"criteria"', json.dumps(snapshot))
            snapshot = self.submit(snapshot, "0", f"submit-{i:03}")
        revision = self.service.readiness(self.learner)["evidence_version"]
        self.assertEqual(self.service.start(self.learner, evidence_version=revision, request_id="start-001"), state)
        self.assertEqual(self.service.start(self.learner, evidence_version=revision, request_id="start-002")["assessment_id"],
                         state["assessment_id"])

    def test_score_bare_wrong_and_alternative_proof(self):
        state = self.start()
        current = self.exercise(state)
        state = self.submit(state, current.answer, "submit-001")
        state = self.submit(state, "0", "submit-002")
        exercise = self.exercise(state)
        # Any valid independent proof can reach the examiner even if its
        # result is written as an equivalent expression instead of a literal.
        proof = f"Разложил числитель по степеням приращения, проверил сокращение. Ответ: {exercise.answer} * 1."
        state = self.submit(state, proof, "submit-003")
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["result"]["score"], 1)
        self.assertEqual(state["result"]["max_score"], 3)
        self.assertEqual(state["result"]["reasoning"], {"verified": 1, "insufficient": 1, "incorrect": 1})
        self.assertEqual([prompt for prompt, _ in self.client.calls], [prompts.ASSESS, prompts.VERIFY_COMPLETION])
        self.assertNotIn(proof, json.dumps(state, ensure_ascii=False))
        review = self.service.return_to_learning(self.learner, state["assessment_id"], request_id="return-001", expected_version=3)
        self.assertEqual(review["mode"], "learning")
        self.assertEqual(review["result"]["score"], 1)
        self.assertNotIn("answer", review["review_exercise"])

    def test_help_and_ready_solution_requests_do_not_advance(self):
        state = self.start()
        lines = [
            ("Мне нужна подсказка", True), ("Дай готовый ответ", False),
            ("Как начать, если я забыл способ?", False), ("Объясни проще", False),
            ("Какой первый шаг?", False), ("Что мне делать дальше?", False),
        ]
        for index, (text, hint) in enumerate(lines):
            result = self.submit(state, text, f"blocked-{index}", hint=hint)
            self.assertEqual(result["question_index"], 1)
            self.assertEqual(result["version"], 0)
            self.assertIn("отключены", result["notice"])
            self.assertEqual(self.submit(state, text, f"blocked-{index}", hint=hint), result)
        self.assertEqual(self.client.calls, [])

    def test_uncertain_student_attempt_still_reaches_examiner(self):
        state = self.start()
        result = self.submit(state, "Не знаю, правильно ли, но обосновал допустимость преобразования.")
        self.assertEqual(result["question_index"], 2)
        self.assertEqual([prompt for prompt, _ in self.client.calls], [prompts.ASSESS, prompts.VERIFY_COMPLETION])

    def test_repeat_version_conflict_and_cross_owner_access(self):
        state = self.start()
        with ThreadPoolExecutor(max_workers=2) as tasks:
            results = list(tasks.map(lambda _: self.submit(state, "0"), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0]["question_index"], 2)
        with self.assertRaises(Conflict):
            self.submit(state, "0", key="submit-other")
        with self.assertRaises(Conflict):
            self.submit(state, "1")
        with self.assertRaises(NotFound):
            self.service.get("different-learner", state["assessment_id"])

    def test_provider_failure_preserves_version_and_can_retry(self):
        state = self.start()
        self.client.failure = ProviderError("offline")
        with self.assertRaises(ProviderError):
            self.submit(state, "Проверил все условия и обосновал переход")
        self.assertEqual(self.service.get(self.learner, state["assessment_id"]), state)
        self.client.failure = None
        self.assertEqual(self.submit(state, "Проверил все условия и обосновал переход")["version"], 1)

    def test_exit_active_work_replays_and_does_not_award_credit(self):
        state = self.start()
        args = {"request_id": "return-001", "expected_version": 0}
        result = self.service.return_to_learning(self.learner, state["assessment_id"], **args)
        self.assertEqual(result["status"], "abandoned")
        self.assertEqual(result["mode"], "learning")
        self.assertEqual(result["review_exercise"], state["exercise"])
        self.assertNotIn("result", result)
        reopened = AssessmentService(self.path, self.client, policy=MasteryPolicy())
        self.assertEqual(reopened.return_to_learning(self.learner, state["assessment_id"], **args), result)
        self.assertEqual(reopened.get(self.learner, state["assessment_id"]), result)

    def test_all_families_generate_verified_references(self):
        for topic in ("rational", "radical", "trigonometric", "remarkable"):
            exercises = generate_exercises([topic], set())
            self.assertEqual([item.difficulty for item in exercises], [1, 2, 3])
            self.assertEqual(len({task_key(item.task) for item in exercises}), 3)
            self.assertEqual(grade_submission(self.client, exercises[0], exercises[0].answer),
                             "insufficient_reasoning")
        self.assertEqual(_rational(3, 6, 2, 5)[2], "22")
        self.assertEqual(task_key("(x²−16)/(x−4) при x → 4."), task_key("(x^2 - 16)/(x - 4) при x->4"))
