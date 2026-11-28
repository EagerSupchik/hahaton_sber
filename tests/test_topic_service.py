"""Regressions for routing, durable topic state and the exercise-to-test boundary."""

import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from app import prompts
from app.assessment_mode import AssessmentService
from app.gigachat import ProviderError
from app.mastery import task_key
from app.service import TutorService
from app.store import Conflict, NotFound, Store
from app.topic_intent import identify_intent
from app.topic_service import TopicService
from evaluation.topic_evaluation import load_scenarios, run_case, solve_generated


class Model:
    def __init__(self):
        self.calls = []
        self.offline = False

    def complete_json(self, system, context):
        self.calls.append(system)
        if self.offline:
            raise ProviderError("offline")
        if system == prompts.ASSESS:
            text = context["student"]
            completed = "предел равен" in text
            return {
                "quality": "correct" if completed else "incorrect", "is_final": completed,
                "reasoning_valid": completed, "misconception": "" if completed else "ошибка подстановки",
                "demonstrated_step": "" if not completed else "Обоснован переход к пределу",
                "conclusion_quote": text if completed else "", "reasoning_quote": text if completed else "",
            }
        if system == prompts.AUDIT:
            return {"safe": True, "reason": "ok"}
        if system == prompts.GUIDE:
            q = ("Почему нельзя делить на ноль?" if context.get("hint")
                 else "Что происходит со знаменателем при приближении к точке?")
            return {"question": q}
        if system == prompts.VERIFY_COMPLETION:
            return {"confirmed": True}
        raise AssertionError("unexpected model role")


class TopicServiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.client = Model()
        self.tutor = TutorService(Store(str(self.directory / "tutor.sqlite")), self.client)
        self.assessment = AssessmentService(str(self.directory / "assessment.sqlite"), self.client)
        self.topic = TopicService(str(self.directory / "topic.sqlite"), self.tutor, {"limits": self.assessment})

    @staticmethod
    def args(state):
        return {"expected_version": state["version"], "request_id": str(uuid4())}

    def issue(self, text="Хочу изучить пределы", knows=False):
        state = self.topic.start("alice", opening_text=text, request_id=str(uuid4()))
        initial = state
        while state["status"] == "diagnosis":
            answer = {"substitution": "Пять", "domain": "Деление на ноль",
                      "root_value": "Три", "trig_argument": "К нулю", "power_parts": "Показатель"}
            state = self.topic.answer_diagnostic("alice", state["trajectory_id"],
                                                text=answer[state["diagnostic"]["checkpoint_id"]] if knows else "не знаю",
                                                **self.args(state))
        return initial, state

    def prove(self, state):
        return self.topic.reply("alice", state["trajectory_id"], text=solve_generated(state["exercise"]["task"]),
                                **self.args(state))

    def test_all_40_documented_routes_are_offline(self):
        cases = load_scenarios()
        for case in cases:
            with self.subTest(case=case["id"]):
                result = run_case(self.topic, self.client, case, live=False, judge=False)
                self.assertTrue(all(result["automatic"].values()), result)
        self.assertFalse(self.client.calls)

    def test_explicit_tasks_and_unavailable_topics_remain_distinct(self):
        self.assertEqual(identify_intent("Реши производную x^2").kind, "solve_task")
        unavailable = self.topic.start("alice", opening_text="Хочу разобраться в производных", request_id="open-0001")
        self.assertEqual(unavailable["status"], "unsupported_topic")
        needs_task = self.topic.start("alice", opening_text="Реши задачу", request_id="open-0002")
        self.assertEqual(needs_task["status"], "needs_task")
        self.assertEqual(needs_task["question"].count("?"), 1)

    def test_review_remarkable_limits_starts_both_relevant_subtopics(self):
        state = self.topic.start("alice", opening_text="Хочу повторить замечательные пределы.",
                                 request_id="open-remarkable")
        self.assertEqual(state["intent"], "review")
        self.assertEqual([entry["id"] for entry in state["plan"][:2]], ["trigonometric", "remarkable"])
        self.assertEqual(identify_intent("Хочу повторить второй замечательный предел").subtopic_id, "remarkable")
        task = self.topic.start("alice", opening_text="Хочу научиться решать конкретную задачу.",
                                request_id="open-concrete")
        self.assertEqual(task["status"], "needs_task")

    def test_diagnostics_initial_level_and_focus(self):
        _, needs_basics = self.issue()
        _, deeper = self.issue("Путаю сопряжённое в пределах", knows=True)
        self.assertEqual(needs_basics["exercise"]["difficulty"], 1)
        self.assertEqual(deeper["exercise"]["difficulty"], 3)
        self.assertEqual(deeper["exercise"]["subtopic_id"], "radical")
        self.assertFalse(self.client.calls)
        self.assertNotIn('"criteria"', json.dumps(deeper))
        self.assertNotIn('"answer"', json.dumps(deeper))

    def test_restore_and_ownership_and_idempotency(self):
        _, state = self.issue()
        action = self.args(state)
        first = self.topic.reply("alice", state["trajectory_id"], text="Пробую подстановку", **action)
        calls = len(self.client.calls)
        self.assertEqual(self.topic.reply("alice", state["trajectory_id"], text="Пробую подстановку", **action), first)
        self.assertEqual(len(self.client.calls), calls)
        other = TopicService(str(self.directory / "topic.sqlite"), self.tutor, {"limits": self.assessment})
        self.assertEqual(other.get("alice", state["trajectory_id"]), first)
        with self.assertRaises(NotFound):
            other.get("bob", state["trajectory_id"])
        with self.assertRaises(Conflict):
            other.reply("alice", state["trajectory_id"], text="Другой запрос", **action)

    def test_outage_keeps_both_learning_revisions_recoverable(self):
        _, state = self.issue()
        action = self.args(state)
        self.client.offline = True
        fallback = self.topic.reply("alice", state["trajectory_id"], text="Пробую подстановку", **action)
        self.assertEqual(self.topic.get("alice", state["trajectory_id"]), fallback)
        self.assertEqual(fallback["exercise"]["messages"][-1]["role"], "assistant")
        self.client.offline = False
        recovered = self.topic.reply("alice", state["trajectory_id"], text="Пробую подстановку", **self.args(fallback))
        self.assertEqual(recovered["version"], state["version"] + 2)

    def test_adaptive_exercises_readiness_and_assessment_are_separate(self):
        _, state = self.issue()
        trajectory = state["trajectory_id"]
        seen = {task_key(state["exercise"]["task"])}
        self.assertFalse(state["assessment_available"])
        state = self.topic.reply("alice", trajectory, text="Можно проще?", hint=True, **self.args(state))
        state = self.prove(state)
        self.assertEqual(state["status"], "between_exercises")
        self.assertFalse(state["assessment_available"])
        for expected_subtopic in ("rational", "radical"):
            state = self.topic.next_exercise("alice", trajectory, **self.args(state))
            exercise = state["exercise"]
            self.assertEqual(exercise["subtopic_id"], expected_subtopic)
            self.assertNotIn(task_key(exercise["task"]), seen)
            seen.add(task_key(exercise["task"]))
            state = self.prove(state)
        self.assertTrue(state["assessment_available"], state)
        state = self.topic.start_assessment("alice", trajectory, **self.args(state))
        self.assertEqual(state["status"], "assessment")
        for _ in range(3):
            exercise = state["assessment"]["exercise"]
            self.assertNotIn(task_key(exercise["task"]), seen)
            state = self.topic.assessment_reply("alice", trajectory, exercise_id=exercise["exercise_id"],
                                                text=solve_generated(exercise["task"]), **self.args(state))
        self.assertEqual(state["assessment"]["result"]["score"], 3)
        self.assertEqual(state["status"], "assessment_result")

    def test_known_weak_subtopics_seed_review_trajectory(self):
        _, state = self.issue()
        state = self.prove(state)
        restart = self.topic.start("alice", opening_text="Повтори предыдущую тему.", request_id="new-review")
        self.assertEqual(restart["intent"], "review")
        self.assertEqual(restart["progress"]["confirmed_subtopic_ids"], ["rational"])
        self.assertIn(restart["topic"]["id"], ("limits",))
