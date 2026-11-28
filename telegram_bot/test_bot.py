"""Exercise the Telegram adapter with real SQLite and no remote services."""

import json
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from sqlite3 import connect
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from app import prompts
from app.gigachat import ProviderError, ProviderFormatError
from app.scenarios import SCENARIOS
from app.service import TutorService
from app.store import Store
from telegram_bot.__main__ import TelegramClient, TelegramError, poll
from telegram_bot.bot import TutorBot
from telegram_bot.generation import find_exercise
from telegram_bot.model import TelegramModel


QUESTION = "Какое свойство обосновывает переход между этими выражениями?"
OPENING = "Какое выражение нужно исследовать в этой задаче?"
HINTS = ("Какое выражение находится под знаком корня?", "Какое обозначение переменной ты видишь под корнем?",
         "Где в условии указано, к какому значению стремится переменная?")


def make_update(chat_id, message_id, text, chat_type="private"):
    return {
        "update_id": 1000 + message_id,
        "message": {"chat": {"id": chat_id, "type": chat_type}, "message_id": message_id, "text": text},
    }


class TestBot(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(str(Path(folder.name) / "tutor.sqlite3"))
        self.model = Mock()
        self.model.complete_json.side_effect = self.complete_json
        self.bot = TutorBot(TutorService(self.store, self.model))

    @staticmethod
    def complete_json(system, context):
        if system.startswith(prompts.GENERATE_COURSE):
            number = len(context["excluded"]) + 2
            return {"items": [{"title": "Новое упражнение", "instruction": "Найди первообразную и проверь её.",
                               "formula": f"∫ {number}x dx", "answer": "ЭТАЛОН", "criteria": "Проверка"}]}
        if system.startswith(prompts.VERIFY_COURSE):
            return {"valid": True}
        if system == prompts.GUIDE:
            if context.get("turn_kind") == "opening":
                return {"question": OPENING}
            if context.get("turn_kind") == "scaffold":
                if "x - 3" in context["task"] and context["scaffold_depth"] == 1:
                    return {"question": "Какое значение переменной нужно подставить в знаменатель?"}
                return {"question": HINTS[min(context["scaffold_depth"], len(HINTS)) - 1]}
            return {"question": QUESTION}
        if system == prompts.AUDIT:
            return {"safe": True, "reason": "ok"}
        if system == prompts.ASSESS:
            return {
                "quality": "partial", "misconception": "", "demonstrated_step": "",
                "is_final": False, "reasoning_valid": False, "conclusion_quote": "", "reasoning_quote": "",
            }
        raise AssertionError(system)

    def send(self, chat_id, message_id, text):
        return self.bot.response(make_update(chat_id, message_id, text))[1]

    def session(self, chat_id):
        with closing(connect(self.store.path)) as db:
            session_id, = db.execute("SELECT session_id FROM telegram_chats WHERE chat_id=?", (chat_id,)).fetchone()
        return self.store.get(session_id)

    def test_ready_and_custom_tasks_have_separate_chats(self):
        self.assertIsNone(self.bot.response(make_update(1, 1, "/start", "group")))
        self.assertIn("/task 1", self.send(1, 2, "/tasks"))
        self.assertIn("Вычисли предел", self.send(1, 3, "/task 1"))
        self.assertIn("Пришли", self.send(2, 1, "/new"))
        self.assertIn("10", self.send(2, 2, "Коротко"))
        task = "Найти производную функции f(x) = x²."
        self.send(2, 3, task)
        self.assertEqual(self.session(1).scenario_id, "limit-radical")
        self.assertEqual(self.session(2).task, task)
        self.send(2, 4, "/new")
        new_task = "Помоги найти предел функции sin(x)/x при x → 0."
        self.send(2, 5, new_task)
        self.assertEqual(self.session(2).task, new_task)
        self.model.complete_json.assert_not_called()

    def test_restart_recovers_question_and_replays_without_another_turn(self):
        self.send(1, 1, "/task 1")
        self.assertEqual(self.send(1, 2, "Попробую преобразовать числитель"), QUESTION)
        self.bot = TutorBot(TutorService(self.store, self.model))
        self.model.reset_mock()
        self.assertEqual(self.send(1, 2, "Попробую преобразовать числитель"), QUESTION)
        self.assertEqual(self.send(1, 3, "/current"), QUESTION)
        self.assertEqual(self.session(1).turn_count, 1)
        self.model.complete_json.assert_not_called()
        hint = self.send(1, 4, "/hint")
        self.assertNotEqual(hint, QUESTION)
        self.assertEqual(self.session(1).turn_count, 2)
        self.assertEqual(self.session(1).last_question, hint)
        self.assertEqual(self.model.complete_json.call_args_list[0].args[1]["turn_kind"], "scaffold")

    def test_backend_upgrade_resumes_a_chat_saved_by_the_old_bot(self):
        self.bot = TutorBot(TutorService(self.store, self.model))
        self.send(1, 1, "/task 2")
        before = self.session(1)
        with closing(connect(self.store.path)) as db, db:
            payload, = db.execute("SELECT payload FROM sessions WHERE id=?", (before.id,)).fetchone()
            legacy = json.loads(payload)
            del legacy["learning_plan"], legacy["hint_count"]
            legacy["messages"] = [{"role": "assistant", "content": OPENING}]
            legacy["last_question"] = OPENING
            db.execute("UPDATE sessions SET payload=? WHERE id=?", (json.dumps(legacy), before.id))

        self.bot = TutorBot(TutorService(self.store, self.model))
        self.assertEqual(self.send(1, 2, "/current"), OPENING)
        self.assertIn("в знаменатель", self.send(1, 3, "не знаю"))
        self.assertEqual(self.send(1, 4, "3"), QUESTION)
        after = self.session(1)
        self.assertEqual(after.id, before.id)
        self.assertEqual(after.turn_count, 2)
        self.assertIsNotNone(after.learning_plan)

    def test_provider_failure_saves_a_question_and_allows_continuation(self):
        self.send(1, 1, "/task 1")
        self.model.complete_json.side_effect = ProviderError("private detail")
        attempt = "Подставлю значение переменной в числитель."
        result = self.send(1, 2, attempt)
        self.assertIn("под корнем", result)
        self.assertNotIn("private detail", result)
        self.assertEqual(self.session(1).turn_count, 1)
        self.model.complete_json.side_effect = self.complete_json
        self.assertEqual(self.send(1, 3, attempt), QUESTION)
        self.assertEqual(self.session(1).turn_count, 2)

    def test_ultra_question_with_module_reaches_shared_math_audit(self):
        self.bot = TutorBot(TutorService(self.store, TelegramModel(self.model)))
        self.send(1, 1, "/new Исследуй сходимость ряда с общим членом a_n = (-1)^n*n/2^n.")
        self.model.complete_json.side_effect = lambda system, context: (
            {"question": "Какой вид имеет модуль общего члена |a_n| для данного ряда?"}
            if system == prompts.GUIDE else self.complete_json(system, context))
        question = self.send(1, 2, "/hint")
        self.assertEqual(question, "Какой вид имеет модуль общего члена для данного ряда?")
        system, context = self.model.complete_json.call_args.args
        self.assertEqual(system, prompts.AUDIT)
        self.assertEqual(context["candidate_question"], question)

        def repeated_question(system, context):
            if system == prompts.GUIDE and context.get("repair_reason") == "repeat":
                return {"question": "Как записать отношение модулей соседних членов ряда?"}
            if system == prompts.GUIDE:
                return {"question": question}
            return self.complete_json(system, context)

        self.model.complete_json.side_effect = repeated_question
        self.assertIn("отношение модулей", self.send(1, 3, "/hint"))

        self.model.complete_json.side_effect = ProviderFormatError("provider internals")
        response = self.send(1, 4, "/hint")
        self.assertTrue(response.endswith("?"))
        self.assertEqual(self.session(1).last_question, response)
        self.assertNotIn("provider internals", response)

    def test_unacknowledged_tutor_turn_is_replayed_from_receipt(self):
        self.send(1, 1, "/task 1")
        session = self.session(1)
        text = "Попробую преобразовать числитель"
        self.bot.tutor.reply(session.id, text=text, expected_version=0, request_id="telegram-1-2")
        self.model.reset_mock()
        self.assertEqual(self.send(1, 2, text), QUESTION)
        self.assertEqual(self.session(1).turn_count, 1)
        self.model.complete_json.assert_not_called()

    def test_tutor_varies_help_for_a_stuck_student(self):
        self.bot = TutorBot(TutorService(self.store, self.model))
        self.send(1, 1, "/task 1")
        first = self.send(1, 2, "/hint")
        easier = self.send(1, 3, "никакую, намекни")
        next_hint = self.send(1, 4, "/hint")
        self.assertEqual(first, OPENING)
        self.assertIn("под знаком корня", easier)
        self.assertIn("под корнем", next_hint)
        self.assertEqual(len({first, easier, next_hint}), 3)
        self.assertEqual(self.send(1, 5, "/current"), next_hint)
        self.assertIn("Я здесь", self.send(1, 6, "эй"))
        session = self.session(1)
        self.assertEqual(session.turn_count, 3)
        self.assertEqual(session.completed_steps, [])
        self.send(1, 7, "/task 2")
        self.assertEqual(self.send(1, 8, "/hint"), OPENING)
        self.assertIn("в знаменатель", self.send(1, 9, "не знаю, помоги"))
        self.assertTrue(any(call.args[1].get("turn_kind") == "scaffold"
                            for call in self.model.complete_json.call_args_list))

    def test_tutor_saves_turns_when_questions_fail_validation(self):
        self.bot = TutorBot(TutorService(self.store, self.model))
        self.send(1, 1, "/new Найти производную функции f(x) = x².")
        self.assertEqual(self.send(1, 2, "Я вспомнил определение производной"), QUESTION)
        different = self.send(1, 3, "другой вопрос")
        self.model.complete_json.side_effect = lambda system, context: {"question": ""}
        simpler = self.send(1, 4, "не знаю, помоги")
        self.assertNotEqual(different, QUESTION)
        self.assertNotEqual(simpler, different)
        self.assertNotIn("x = 4", simpler)
        session = self.session(1)
        self.assertEqual(session.last_question, simpler)
        self.assertEqual([message.role for message in session.messages[-2:]], ["user", "assistant"])
        self.assertEqual(session.messages[-2].content, "не знаю, помоги")
        self.assertEqual(session.messages[-1].content, simpler)

    def test_student_answer_continues_the_current_method(self):
        self.bot = TutorBot(TutorService(self.store, self.model))
        self.send(1, 1, "/task 2")
        original = self.send(1, 2, "/hint")
        self.assertIn("в знаменатель", self.send(1, 3, "никакую, намекни"))
        attempt = "При подстановке тройки получается ноль, дальше не знаю."

        def model(system, context):
            if system == prompts.ASSESS:
                return {**self.complete_json(system, context), "demonstrated_step": "Подставил число в знаменатель"}
            if system == prompts.GUIDE:
                self.assertEqual(context["student"], attempt)
                self.assertEqual(context["scaffold_return_goal"], original)
                self.assertFalse(context["hint"])
                return {"question": "Какие слагаемые ты видишь в числителе?"}
            return self.complete_json(system, context)

        self.model.complete_json.side_effect = model
        self.assertIn("слагаемые", self.send(1, 4, attempt))
        self.assertEqual(self.session(1).completed_steps, ["Подставил число в знаменатель"])

    def test_rejected_question_after_an_incorrect_answer_asks_for_reasoning(self):
        self.bot = TutorBot(TutorService(self.store, self.model))
        self.send(1, 1, "/task 2")
        self.send(1, 2, "/hint")

        def reject(system, context):
            if system == prompts.GUIDE:
                return {"question": "Где в условии записан знаменатель?" if context.get("repair_reason") else ""}
            if system == prompts.AUDIT:
                return self.complete_json(system, context)
            return {**self.complete_json(system, context), "quality": "incorrect"}

        self.model.complete_json.side_effect = reject
        question = self.send(1, 3, "Это синус.")
        self.assertIn("знаменатель", question)
        self.assertNotIn("производную", question)

    def test_generate_calls_gigachat_for_the_selected_topic(self):
        reply = self.send(1, 1, "/generate интеграл")
        session = self.session(1)
        self.assertIn(session.task, reply)
        self.assertNotIn("ЭТАЛОН", reply)
        generation, verification = self.model.complete_json.call_args_list
        self.assertIn("помещай только в formula", generation.args[0])
        self.assertEqual(generation.args[1]["study_context"]["topic"], "Интегралы")
        self.assertTrue(verification.args[0].startswith(prompts.VERIFY_COURSE))
        self.send(1, 2, "/generate интегралы")
        self.assertNotEqual(self.session(1).task, session.task)

    def test_generate_handles_missing_and_unknown_topics_and_replayed_updates(self):
        update = make_update(1, 1, "/generate")
        first = self.bot.response(update)
        session = self.session(1)
        self.assertIn("∫", session.task)
        self.assertEqual(self.bot.response(update), first)
        self.assertEqual(self.model.complete_json.call_count, 2)
        with closing(connect(self.store.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 1)
        self.assertIn("пределы, производные, интегралы", self.send(1, 2, "/generate неизвестная тема"))
        self.assertEqual(self.session(1).id, session.id)


class TestTelegramTransport(unittest.TestCase):
    def test_api_formats_both_limits_and_escapes_text(self):
        cases = (r"\lim_{x\to 0}\frac{\sqrt{1+x}-1}{x}", r"\lim_{x\to 3}\frac{x^2-9}{x-3}")
        client = TelegramClient("123:fake")
        for scenario, formula in zip(SCENARIOS, cases):
            with self.subTest(scenario=scenario["id"]):
                with patch.object(client, "_call") as call:
                    client.send(12, scenario["task"] + "\n\nЧто следует из x < 1 & x > 0?")
                method, data = call.call_args.args
                self.assertEqual(method, "sendRichMessage")
                rendered = data["rich_message"]["markdown"]
                self.assertIn(f"$${formula}$$", rendered)
                self.assertIn(r"x \< 1 \& x \> 0", rendered)
                self.assertNotIn("```", rendered)
        with patch.object(client, "_call") as call:
            client.send(12, "x < 1 & y > 0. [*]")
        self.assertEqual(call.call_args.args, ("sendMessage", {
            "chat_id": 12, "text": r"x \< 1 \& y \> 0\. \[\*\]", "parse_mode": "MarkdownV2",
        }))

    def test_api_falls_back_to_compact_markdown_for_unsupported_rich_messages(self):
        client = TelegramClient("123:fake")
        with patch.object(client, "_call", side_effect=[TelegramError(404), {}]) as call:
            client.send(12, SCENARIOS[0]["task"] + "\n\nС чего начнёшь?")
        self.assertEqual([entry.args[0] for entry in call.call_args_list], ["sendRichMessage", "sendMessage"])
        message = call.call_args.args[1]
        self.assertEqual(message["parse_mode"], "MarkdownV2")
        self.assertIn(r"\(√\(1 \+ x\) − 1\) / x*", message["text"])
        self.assertNotIn("```", message["text"])

    def test_generated_exercise_uses_the_same_markdown_transport(self):
        client = TelegramClient("123:fake")
        exercise = find_exercise("Найди неопределённый интеграл и обоснуй свой ход.\n∫ (2x² − 2x + 2) dx")
        with patch.object(client, "_call") as call:
            client.send(12, exercise.statement + "\n\nКак начнёшь?")
        method, data = call.call_args.args
        self.assertEqual(method, "sendRichMessage")
        self.assertIn(f"$${exercise.latex}$$", data["rich_message"]["markdown"])

    def test_matrix_with_escaped_tex_in_wording_uses_readable_rows(self):
        wording = r"Найдите обратную матрицу для A = \(begin{pmatrix} 2 \& 3 \\-1 \& 4 \) end{pmatrix}"
        client = TelegramClient("123:fake")
        for heading, instruction, formula in (
            ("Разбор на примере", wording, "A"),
            ("Практическая работа 1/3", "Найди обратную матрицу.", r"A=\begin{pmatrix}2&3\\-1&4\end{pmatrix}"),
            ("Разбор на примере", wording, r"A=\begin{pmatrix}2&3\\-1&4\end{pmatrix}"),
        ):
            with self.subTest(heading=heading, instruction=instruction), patch.object(client, "_call") as call:
                client.send(12, f"{heading}\n\n{instruction}\n{formula}\n\nКак начнёшь?")
                method, payload = call.call_args.args
                self.assertEqual(method, "sendMessage")
                self.assertIn("⎛ 2   3 ⎞\n⎝ −1   4 ⎠", payload["text"])
                self.assertEqual(payload["text"].count("⎛"), 1)
                self.assertNotIn("pmatrix", payload["text"])

    def test_matrix_in_new_plain_text_format_uses_readable_rows(self):
        client = TelegramClient("123:fake")
        with patch.object(client, "_call") as call:
            client.send(12, "Разбор на примере\n\nНайди обратную матрицу.\nA = [[2, 3], [-1, 4]]\n\nКак начнёшь?")
        method, payload = call.call_args.args
        self.assertEqual(method, "sendMessage")
        self.assertIn("⎡ 2   3 ⎤\n⎣ −1   4 ⎦", payload["text"])

    def test_practice_verdict_keeps_matrix_format_without_duplicating_it(self):
        client = TelegramClient("123:fake")
        text = ("Неверно.\n\nПрактическая работа 3/3\n\nНайди обратную матрицу. A = [[2, 1], [3, 2]].\n"
                "A = [[2, 1], [3, 2]]\n\nПришли итоговый ответ.")
        with patch.object(client, "_call") as call:
            client.send(12, text)
        method, payload = call.call_args.args
        self.assertEqual(method, "sendMessage")
        self.assertIn("*Неверно\\.*", payload["text"])
        self.assertEqual(payload["text"].count("⎡ 2   1 ⎤\n⎣ 3   2 ⎦"), 1)
        self.assertNotIn(r"\[\[", payload["text"])

    def test_series_uses_a_math_block_and_has_a_plain_fallback(self):
        client = TelegramClient("123:fake")
        text = "Разбор на примере\n\nИсследуй ряд.\nΣ[n=1 to ∞] (-1)^n * n / 3^n\n\nКак начнёшь?"
        with patch.object(client, "_call", side_effect=[TelegramError(404), {}]) as call:
            client.send(12, text)
        self.assertEqual([item.args[0] for item in call.call_args_list], ["sendRichMessage", "sendMessage"])
        rich = call.call_args_list[0].args[1]["rich_message"]["markdown"]
        self.assertIn(r"$$\sum_{n=1}^{\infty} \frac{(-1)^n \cdot  n}{3^n}$$", rich)
        self.assertIn("Σ", call.call_args_list[1].args[1]["text"])

    def test_series_with_parenthesized_factorial_renders_as_a_fraction(self):
        client = TelegramClient("123:fake")
        with patch.object(client, "_call") as call:
            client.send(12, "Разбор на примере\n\nИсследуй ряд.\nΣ[n=1 to ∞] (n! / 3^n)\n\nКак начнёшь?")
        method, payload = call.call_args.args
        self.assertEqual(method, "sendRichMessage")
        self.assertIn(r"$$\sum_{n=1}^{\infty} \frac{n!}{3^n}$$", payload["rich_message"]["markdown"])

    def test_limit_with_absolute_value_renders_with_the_series_term(self):
        client = TelegramClient("123:fake")
        with patch.object(client, "_call") as call:
            client.send(12, "Разбор на примере\n\nИсследуй ряд.\na_n = (-1)^n * n! / 3^n; L = lim[n→∞] |a_{n+1}/a_n|\n\nКак начнёшь?")
        method, payload = call.call_args.args
        self.assertEqual(method, "sendRichMessage")
        self.assertIn(r"\lim_{n\to \infty} \left|a_{n+1}/a_n\right|", payload["rich_message"]["markdown"])

    def test_poll_confirms_update_after_retrying_delivery(self):
        update = make_update(12, 34, "/start")
        telegram = Mock()
        telegram.updates.side_effect = [[update], [update], KeyboardInterrupt()]
        telegram.send.side_effect = [TelegramError(429, 4), None]
        bot = Mock()
        bot.response.return_value = (12, "Ответ")
        with patch("telegram_bot.__main__.time.sleep") as wait, self.assertLogs(level="WARNING"):
            with self.assertRaises(KeyboardInterrupt):
                poll(bot, telegram)
        wait.assert_called_once_with(4)
        self.assertEqual([call.args for call in telegram.updates.call_args_list], [(None,), (None,), (1035,)])
        self.assertEqual([call.args for call in telegram.send.call_args_list], [(12, "Ответ"), (12, "Ответ")])

    def test_api_sends_json_and_requests_one_update(self):
        response = BytesIO(b'{"ok":true,"result":[]}')
        response.status = 200
        with patch("telegram_bot.__main__.urlopen", return_value=response) as open_request:
            self.assertEqual(TelegramClient("123:fake").updates(1035), [])
        request = open_request.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertTrue(request.full_url.endswith("/getUpdates"))
        self.assertEqual(json.loads(request.data), {
            "timeout": 25, "limit": 1, "allowed_updates": ["message"], "offset": 1035,
        })
