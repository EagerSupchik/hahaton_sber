"""Behavioral checks for explanation, audit, and the public dialogue journal."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from app import prompts
from app.gigachat import ProviderError
from app.pedagogy import asks_for_answer, reply_structure_rejection
from app.scaffolding import asks_for_simplification, dialogue_intent
from app.service import TutorService
from app.store import Store
from evaluation.dialogue_ai08 import format_matches, load_cases, reply_format
from evaluation.free_dialogue import Dialogue
from test_tutor import FakeModel, assessment


APPROVED = {"safe": True, "reason": "ok"}
EXPLANATION = "Речь о той части выражения, которую мы обсуждали в предыдущем вопросе."
QUESTION = "Какую часть исходного выражения ты сейчас проверяешь?"


class DialogueTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(str(Path(directory.name) / "tutor.sqlite"))
        self.model = FakeModel()
        self.tutor = TutorService(self.store, self.model)
        self.state = self.tutor.create(scenario_id="limit-radical")

    def send(self, text, request_id=None, *, hint=False):
        return self.tutor.reply(self.state["id"], text=text, request_id=request_id or str(uuid4()),
                                expected_version=self.state["version"], hint=hint)

    def test_labelled_cases_route_to_expected_formats_and_model_stages(self):
        cases = load_cases()
        self.assertGreaterEqual(len(cases), 20)
        self.assertEqual(len({case["id"] for case in cases}), len(cases))
        questions = (
            QUESTION, "Как ты свяжешь свой вывод с условием задачи?",
            "Как ты проверишь использованное свойство?",
            "Какое ограничение нужно проверить перед твоим переходом?",
        )
        for case in cases:
            with self.subTest(case=case["id"]), TemporaryDirectory() as directory:
                model = FakeModel()
                runner = Dialogue(Path(directory), model)
                mode = case.get("mode", "learning")
                runner.issue({"op": "assessment_probe"} if mode == "assessment" else {
                    "op": "exercise", "task": case.get("task"), "scenario_id": case.get("scenario_id"),
                })
                for index, turn in enumerate(case["turns"]):
                    text, intent = turn["text"], turn["intent"]
                    self.assertTrue(turn["focus"])
                    checked_intent = "redirect" if asks_for_answer(text) else dialogue_intent(text)
                    self.assertEqual(checked_intent, intent)
                    roles = []
                    repeated_clarification = intent == "clarify" and mode != "assessment" and (
                        runner.tutor.store.get(runner.state["id"]).stuck_count > 0
                    )
                    if mode != "assessment" and intent != "redirect" and not (
                        repeated_clarification or intent == "simplify"
                        or (intent == "practice" and asks_for_simplification(text))
                    ):
                        if intent in {"practice", "check_attempt"}:
                            model.responses.append(assessment())
                            roles.append(prompts.ASSESS)
                        model.responses.extend([{
                            "explanation": EXPLANATION if intent != "practice" else "",
                            "question": "" if intent == "clarify" else questions[index],
                        }, APPROVED])
                        roles.extend((prompts.GUIDE, prompts.AUDIT))
                    before = runner.state
                    start = len(model.calls)
                    state = runner.issue({"op": "reply", "text": text})
                    reply = state["notice"] if mode == "assessment" else state["messages"][-1]["content"]
                    if mode != "assessment" and intent == "redirect":
                        self.assertTrue(reply.startswith("Давай вернёмся к нашей задаче. "), reply)
                    else:
                        self.assertTrue(format_matches(turn["format"], reply_format(reply, mode)), reply)
                    self.assertEqual([role for role, _ in model.calls[start:]], roles)
                    if mode == "assessment":
                        self.assertEqual({k: v for k, v in state.items() if k != "notice"},
                                         {k: v for k, v in before.items() if k != "notice"})
                    else:
                        self.assertIsNone(reply_structure_rejection(reply, state["task"], text))
                        self.assertEqual(state["version"], before["version"] + 1)

    def test_explanation_only_replays_and_preserves_last_question_after_restart(self):
        opening = self.state["messages"][-1]["content"]
        self.model.responses = [{"explanation": EXPLANATION, "question": ""}, APPROVED]
        reply = self.send("Что ты имеешь в виду?", "clarify-001")
        self.assertEqual(reply["messages"][-1]["content"], EXPLANATION)
        self.assertEqual(reply["difficulty"], self.state["difficulty"])
        self.assertEqual(reply["completed_steps_count"], 0)
        self.assertEqual(self.store.get(self.state["id"]).hint_count, 1)
        self.tutor = TutorService(Store(self.store.path), self.model)
        self.assertEqual(self.send("Что ты имеешь в виду?", "clarify-001"), reply)
        self.assertEqual(len(self.model.calls), 2)

        self.state = reply
        self.model.responses = [assessment(), {"explanation": "", "question": QUESTION}, APPROVED]
        self.send("Я проверяю выражение под корнем.")
        _, context = self.model.calls[-3]
        self.assertEqual(context["last_question"], opening)
        self.assertEqual(context["recent_questions"], [opening])

    def test_entire_reply_passes_audit_and_one_repair(self):
        leaked = "После твоего сокращения остаётся непрерывное выражение."
        self.model.responses = [
            {"explanation": leaked, "question": QUESTION}, {"safe": False, "reason": "leak"},
            {"explanation": EXPLANATION, "question": ""}, APPROVED,
        ]
        reply = self.send("Что именно нужно сделать?")
        self.assertEqual(reply["messages"][-1]["content"], EXPLANATION)
        self.assertEqual(self.model.calls[1][1]["candidate_reply"], f"{leaked} {QUESTION}")
        self.assertEqual(self.model.calls[2][1]["repair_reason"], "leak")
        self.assertEqual(self.model.calls[3][1]["candidate_reply"], EXPLANATION)

    def test_mixed_reply_keeps_repeat_detection_on_question(self):
        opening = self.state["messages"][-1]["content"]
        self.model.responses = [
            assessment(), {"explanation": EXPLANATION, "question": opening},
            {"explanation": "", "question": QUESTION}, APPROVED,
        ]
        response = self.send("Проверяю дробь.")
        self.assertEqual(response["messages"][-1]["content"], QUESTION)
        self.assertEqual(self.model.calls[-2][1]["repair_reason"], "repeat")
        self.state = response
        self.model.responses = [{"explanation": EXPLANATION, "question": QUESTION}, APPROVED]
        response = self.send("Что ты имеешь в виду?")
        self.assertEqual(response["messages"][-1]["content"], f"{EXPLANATION} {QUESTION}")

    def test_invalid_prefix_never_gets_to_audit(self):
        for prefix in ("Подставляем x=0.", "Решение — это сокращение.", "Первый вопрос? Второй шаг.",
                       "Для корня подходят неотрицательные значения переменной.",
                       "Это ограничение задаёт область, в которой производная существует.",
                       "Нужно разложить числитель на множители."):
            with self.subTest(prefix=prefix):
                self.model.calls.clear()
                self.model.responses = [{"explanation": prefix, "question": QUESTION}]
                if prefix != "Решение — это сокращение.":
                    self.model.responses.append({"explanation": "", "question": ""})
                response = self.send("Что ты имеешь в виду?")
                self.state = response
                self.assertNotIn(prefix, response["messages"][-1]["content"])
                self.assertNotIn(prompts.AUDIT, [role for role, _ in self.model.calls])

    def test_question_cannot_bundle_two_new_steps(self):
        reply = "Можно ли разложить числитель и сократить общий множитель?"
        self.assertEqual(reply_structure_rejection(reply), "multiple_clauses")

    def test_unsafe_optional_prefix_is_removed_before_audit(self):
        self.model.responses = [assessment(), {
            "explanation": "Для корня подходят неотрицательные значения переменной.", "question": QUESTION,
        }, APPROVED]
        reply = self.send("Проверяю часть исходного выражения.")
        self.assertEqual(reply["messages"][-1]["content"], QUESTION)
        self.assertEqual(self.model.calls[-1][1]["candidate_reply"], QUESTION)

    def test_audit_transport_failure_uses_programmatic_clarification_and_replays(self):
        self.model.responses = [{"explanation": EXPLANATION, "question": ""}, ProviderError("offline")]
        result = self.send("Что ты имеешь в виду?", "clarify-002")
        self.assertEqual(result["version"], 1)
        self.assertNotEqual(result["messages"][-1]["content"], EXPLANATION)
        self.assertEqual(self.send("Что ты имеешь в виду?", "clarify-002"), result)
        self.assertEqual(len(self.model.calls), 2)

    def test_explicit_clarification_survives_client_hint_flag(self):
        self.model.responses = [{"explanation": EXPLANATION, "question": ""}, APPROVED]
        reply = self.send("Я не понимаю твой вопрос.", hint=True)
        self.assertEqual(reply["messages"][-1]["content"], EXPLANATION)
        self.assertEqual(reply["difficulty"], self.state["difficulty"])
        self.assertFalse(self.model.calls[0][1]["hint"])


if __name__ == "__main__":
    unittest.main()
