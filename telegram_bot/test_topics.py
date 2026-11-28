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
from telegram_bot.__main__ import TelegramClient, TelegramError
from telegram_bot.bot import TutorBot
from telegram_bot.topics import EXPLAIN_EXAMPLE


class Model:
    def __init__(self):
        self.generations = []
        self.verifications = []
        self.explanations = []
        self.grades = iter(("verified", "insufficient_reasoning", "incorrect"))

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
        if system == EXPLAIN_EXAMPLE:
            self.explanations.append(context)
            return {"explanation": "Возьми производную от ответа и сравни её с подынтегральной функцией."}
        if system == prompts.GRADE_COURSE:
            return {"status": next(self.grades)}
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
        self.assertEqual(payload["difficulty"], 1)
        evidence = payload["study_context"]["student_answers"]
        self.assertEqual([item["answer"] for item in evidence], [answer])
        self.assertIn("Не проверена производная", evidence[0]["mistakes"])
        review_system, verification = self.model.verifications[-1]
        self.assertIn("Верни false", review_system)
        self.assertEqual(verification["topic_focus"]["student_answers"], evidence)

        next_task = self.send(10, "Первообразная x² + C, проверил производной.")
        self.assertIn("2/3", next_task)
        self.assertEqual(self.send(10, "Первообразная x² + C, проверил производной."), next_task)
        self.bot = TutorBot(self.tutor, self.download)
        self.assertIn("2/3", self.send(11, "/practice"))
        self.assertIn("3/3", self.send(12, "Получаю x² + C."))
        final = self.send(13, "Получается x³.")
        self.assertIn("Обосновано 1 из 3", final)
        self.assertNotIn("ЭТАЛОН", final)
        self.assertIn("1/3", self.send(14, "/practice"))
        updated = self.model.generations[-1][1]["study_context"]["student_answers"]
        self.assertEqual(updated[0]["grade"], "incorrect")
        self.assertIn("∫", updated[0]["task"])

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
        self.assertEqual(method, "sendMessage")
        self.assertIn("*∫ 10x dx*", payload["text"])

    def test_explain_uses_the_current_question_and_verified_example(self):
        self.send(1, "/newtopic интегралы")
        self.assertIn("Сначала пришли вопрос", self.send(2, "/explain"))
        question = "Как проверить первообразную?"
        self.send(3, "/study " + question)
        self.assertIn("Возьми производную", self.send(4, "/explain"))
        context = self.model.explanations[-1]
        self.assertEqual(context["study_question"], question)
        self.assertEqual(context["verified_solution"]["answer"], "ЭТАЛОН_ПРИВАТНЫЙ")
        self.assertIn("∫", context["task"])
        self.assertIn("Сначала ответь", self.send(5, "/practice"))

    def test_explain_formats_steps_and_repairs_broken_latex(self):
        self.send(1, "/newtopic Ряды")
        self.send(2, "/study")
        explanation = ("Проверим ряд $\\sum_{n=1}^{\\infty} \\frac{n^{2}}{e^{n}}$.\n\n"
                       "**Шаг 1:** найдём отношение $(n+1)$-го члена к $n$-му.\n"
                       "$$\frac{a_{n+1}}{a_n}=rac{(n+1)^2}{n^{2}}\times\\frac{1}{e}.$\n$\n"
                       "**Шаг 2:** вычислим предел.")
        with patch.object(self.model, "complete_json", return_value={"explanation": explanation}):
            reply = self.send(3, "/explain")
        client = TelegramClient("123:fake")
        with patch.object(client, "_call", side_effect=[TelegramError(404), {}]) as call:
            client.send(10, reply)
        method, rich = call.call_args_list[0].args
        self.assertEqual(method, "sendRichMessage")
        markdown = rich["rich_message"]["markdown"]
        self.assertIn("**Шаг 1:**", markdown)
        self.assertIn(r"$\sum_{n=1}^{\infty} \frac{n^{2}}{e^{n}}$", markdown)
        expected_formula = r"\frac{a_{n+1}}{a_n}=\frac{(n+1)^2}{n^{2}}\times\frac{1}{e}."
        self.assertIn(f"$${expected_formula}$$", markdown)
        self.assertNotIn("\x0c", markdown)
        method, fallback = call.call_args_list[1].args
        self.assertEqual(method, "sendMessage")
        self.assertIn("*Шаг 1:*", fallback["text"])
        for artifact in ("$", "frac", "imes", "**"):
            self.assertNotIn(artifact, fallback["text"])
        self.assertIn("×", fallback["text"])

    def test_provider_outage_keeps_topic_for_retry_without_local_generation(self):
        self.send(1, "/newtopic Ряды")
        with patch.object(self.model, "complete_json", side_effect=ProviderError("Время подключения истекло")):
            with self.assertLogs("telegram_bot.topics", "WARNING"):
                self.assertIn("Повтори /study", self.send(2, "/study"))
            self.assertIn("Тема «Ряды»", self.send(3, "/current"))
        self.assertIn("Разбор на примере", self.send(4, "/study"))
        self.assertEqual(self.model.generations[-1][1]["study_context"]["topic"], "Ряды")
