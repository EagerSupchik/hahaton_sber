"""Exercise topic isolation, material uploads, and evidence-led practice."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from app import prompts
from app.gigachat import ProviderError
from app.store import Store
from app.service import TutorService
from telegram_bot import test_bot as fixtures
from telegram_bot.__main__ import TelegramClient
from telegram_bot.bot import TutorBot
from telegram_bot.topics import PRACTICE_GRADE, PRACTICE_REVIEW, FocusedCourseClient


class Model:
    def __init__(self):
        self.generations = []
        self.verifications = []
        self.grades = iter(("verified", "incorrect", "incorrect"))
        self.last_grading = None
        self.last_guide = None

    def complete_json(self, system, context):
        if system.startswith(prompts.GENERATE_COURSE):
            self.generations.append((system, context))
            number = len(self.generations) * 10
            return {"items": [
                {"title": f"Пример {i + 1}", "instruction": "Найди первообразную и обоснуй метод.",
                 "formula": f"∫ {number + i}x dx", "answer": "ЭТАЛОН_ПРИВАТНЫЙ", "criteria": "КРИТЕРИИ_ПРИВАТНЫЕ"}
                for i in range(context["count"])
            ]}
        if system.startswith(prompts.VERIFY_COURSE):
            self.verifications.append((system, context))
            return {"valid": True}
        if system == PRACTICE_REVIEW:
            self.verifications.append((system, context))
            return {"valid": True, "feedback": ""}
        if system == PRACTICE_GRADE:
            self.last_grading = context
            return {"status": next(self.grades)}
        if system == prompts.GUIDE:
            self.last_guide = context
        if system == prompts.ASSESS:
            return {**fixtures.TestBot.complete_json(system, context), "misconception": "Не проверена производная"}
        return fixtures.TestBot.complete_json(system, context)


class TestTopics(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.model = Model()
        self.download = Mock(return_value="Конспект: проверь результат дифференцированием.".encode())
        self.tutor = TutorService(Store(str(Path(folder.name) / "tutor.sqlite3")), self.model)
        self.bot = TutorBot(self.tutor, self.download)

    def send(self, number, text, chat=10):
        return self.bot.response(fixtures.make_update(chat, number, text))[1]

    def test_numeric_matrix_grading_rejects_garbage_and_compares_equivalent_entries(self):
        model = Mock()
        client = FocusedCourseClient(model)
        context = {"task": "Найди обратную матрицу.", "answer": "A⁻¹ = [[2, -1/2], [-3, 2]]", "criteria": ""}
        for answer, expected in (("a32a323", "incorrect"), ("[[2, −0.5], [-3, 2]]", "verified"),
                                 ("[[2, 0.5], [-3, 2]]", "incorrect"), ("[[2, -1/2]]", "incorrect")):
            with self.subTest(answer=answer):
                result = client.complete_json(prompts.GRADE_COURSE, {**context, "student": answer})
                self.assertEqual(result, {"status": expected})
        model.complete_json.assert_not_called()

    def test_example_answer_and_material_guide_a_saved_practice(self):
        self.assertIn("Интегралы", self.send(1, "Новая тема"))
        self.assertIn("Тема «Интегралы»", self.send(2, "3"))
        document = fixtures.make_update(10, 3, "")
        document["message"]["document"] = {"file_id": "doc-id", "file_name": "notes.md", "file_size": 250}
        self.assertIn("Материал добавлен", self.bot.response(document)[1])
        self.assertIn("Материал добавлен", self.bot.response(document)[1])
        self.download.assert_called_once()
        self.assertIn("Сначала ответь", self.send(4, "/practice"))
        self.assertEqual(self.model.generations, [])

        question = "Как проверить первообразную?"
        example = self.send(5, question)
        self.assertIn("Разбор на примере", example)
        self.assertNotIn("ЭТАЛОН", example)
        lesson_system, lesson = self.model.generations[-1]
        self.assertIn("именно", lesson_system)
        self.assertEqual(lesson["study_context"]["study_question"], question)
        self.assertIn("Конспект", lesson["study_context"]["materials"])
        self.assertEqual(lesson["study_context"]["materials"].count("Конспект"), 1)
        self.send(6, "/hint")
        self.assertIn("Сначала ответь", self.send(7, "/practice"))
        answer = "Дифференцирую x² и получаю 2x."
        self.send(8, answer)
        self.assertIn("Практическая работа 1/3", self.send(9, "/practice"))
        system, payload = self.model.generations[-1]
        self.assertIn("Главный критерий", system)
        self.assertEqual(prompts.RESPONSE_FIELDS[system], prompts.RESPONSE_FIELDS[prompts.GENERATE_COURSE])
        self.assertEqual(payload["count"], 3)
        self.assertEqual(payload["format"], "short")
        self.assertEqual(payload["difficulty"], 1)
        evidence = payload["study_context"]["student_answers"]
        self.assertEqual([item["answer"] for item in evidence], [answer])
        self.assertIn("Не проверена производная", evidence[0]["mistakes"])
        review_system, verification = self.model.verifications[-1]
        self.assertEqual(review_system, PRACTICE_REVIEW)
        self.assertEqual(len(verification["items"]), 3)
        self.assertNotIn("topic_focus", verification)

        next_task = self.send(10, "x² + C")
        self.assertTrue(next_task.startswith("Верно.\n\n"))
        self.assertIn("2/3", next_task)
        self.assertEqual(self.model.last_grading["format"], "short")
        self.assertEqual(self.send(10, "x² + C"), next_task)
        self.bot = TutorBot(self.tutor, self.download)
        self.assertIn("2/3", self.send(11, "/practice"))
        self.assertIn("Неверно.\n\nПрактическая работа 3/3", self.send(12, "Получаю x² + C."))
        final = self.send(13, "Получается x³.")
        self.assertTrue(final.startswith("Неверно.\n\n"))
        self.assertIn("Верных ответов 1 из 3", final)
        self.assertIn("/review 2", final)
        self.assertNotIn("ЭТАЛОН", final)
        self.bot = TutorBot(self.tutor, self.download)
        review = self.send(14, "/review 2")
        self.assertIn("Разбор на примере", review)
        self.assertIn("∫ 21x dx", review)
        self.assertNotIn("ЭТАЛОН", review)
        self.send(15, "/hint")
        self.assertEqual(self.model.last_guide["study_context"]["assessment_submission"], "Получаю x² + C.")
        self.send(16, "Почему здесь нужно увеличить степень?")
        self.assertEqual(self.model.last_guide["task"].splitlines()[-1], "∫ 21x dx")
        self.assertEqual(len(self.model.generations), 2)
        self.assertIn("1/3", self.send(17, "/practice"))
        updated = self.model.generations[-1][1]["study_context"]["student_answers"]
        self.assertEqual(updated[0]["grade"], "incorrect")
        self.assertIn("∫", updated[0]["task"])

    def test_practice_retry_uses_review_feedback_and_avoids_the_study_example(self):
        self.send(1, "/newtopic Интегралы")
        self.send(2, "/study")
        answer = "Проверяю первообразную дифференцированием."
        self.send(3, answer)
        original = self.model.complete_json
        reviews = iter(({"valid": False, "feedback": "Во втором задании не задан параметр."},
                        {"valid": True, "feedback": ""}))

        def model(system, context):
            return next(reviews) if system == PRACTICE_REVIEW else original(system, context)

        with patch.object(self.model, "complete_json", side_effect=model):
            self.assertIn("Практическая работа 1/3", self.send(4, "/practice"))
        first, retry = [context for _, context in self.model.generations[-2:]]
        self.assertNotIn("review_feedback", first)
        self.assertEqual(retry["review_feedback"], "Во втором задании не задан параметр.")
        self.assertEqual(len(retry["previous_items"]), 3)
        self.assertIn("∫ 10x dx", retry["excluded"])
        self.assertEqual(retry["study_context"]["student_answers"][0]["answer"], answer)

    def test_other_topic_and_other_chat_keep_their_own_answers(self):
        self.send(1, "/newtopic Интегралы")
        self.send(2, "/materials Конспект только первой темы")
        self.send(3, "/study")
        self.send(4, "Применяю формулу степенной первообразной.")
        self.send(5, "/newtopic Производные")
        self.assertIn("Сначала ответь", self.send(6, "/practice"))
        self.assertIn("пока нет тем", self.send(1, "/topics", chat=11))
        self.assertIn("через /topics", self.send(2, "/study", chat=11))
        self.assertIn("Интегралы", self.send(7, "/topic 1"))
        self.assertIn("Разбор на примере", self.send(8, "/current"))
        self.assertIn("Разбор на примере", self.send(9, "Почему здесь можно интегрировать слагаемые отдельно?"))
        context = self.model.generations[-1][1]["study_context"]
        self.assertIn("Почему здесь", context["study_question"])
        self.assertEqual(context["materials"], "Конспект только первой темы")
        self.assertEqual(len(context["student_answers"]), 1)

    def test_topic_math_is_sent_as_markdown(self):
        self.send(1, "/newtopic интегралы")
        text = self.send(2, "/study")
        client = TelegramClient("123:fake")
        with patch.object(client, "_call") as call:
            client.send(10, text)
        method, payload = call.call_args.args
        self.assertEqual(method, "sendRichMessage")
        self.assertIn(r"$$\int  10x dx$$", payload["rich_message"]["markdown"])

    def test_removed_explain_is_not_available_in_topic(self):
        self.assertNotIn("/explain", self.send(1, "/newtopic Ряды"))
        self.assertNotIn("/explain", self.send(2, "/study"))
        with patch.object(self.model, "complete_json") as model:
            self.assertIn("В теме доступны", self.send(3, "/explain"))
            model.assert_not_called()

    def test_provider_outage_keeps_topic_for_retry_without_local_generation(self):
        self.send(1, "/newtopic Ряды")
        with patch.object(self.model, "complete_json", side_effect=ProviderError("Время подключения истекло")):
            with self.assertLogs("telegram_bot.topics", "WARNING"):
                self.assertIn("Повтори /study", self.send(2, "/study"))
            self.assertIn("Тема «Ряды»", self.send(3, "/current"))
        self.assertIn("Разбор на примере", self.send(4, "/study"))
        self.assertEqual(self.model.generations[-1][1]["study_context"]["topic"], "Ряды")
