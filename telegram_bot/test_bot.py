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
from app.gigachat import ProviderError
from app.scenarios import SCENARIOS
from app.service import TutorService
from app.store import Store
from telegram_bot.__main__ import TelegramClient, TelegramError, poll
from telegram_bot.bot import TutorBot
from telegram_bot.dialogue import TelegramTutorService
from telegram_bot.generation import find_exercise, generate_exercise


QUESTION = "Какое свойство обосновывает переход между этими выражениями?"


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
        if system == prompts.GUIDE:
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
        self.assertTrue(self.model.complete_json.call_args_list[0].args[1]["hint"])

    def test_backend_upgrade_resumes_a_chat_saved_by_the_old_bot(self):
        self.bot = TutorBot(TelegramTutorService(self.store, self.model))
        self.send(1, 1, "/task 2")
        before = self.session(1)
        with closing(connect(self.store.path)) as db, db:
            payload, = db.execute("SELECT payload FROM sessions WHERE id=?", (before.id,)).fetchone()
            legacy = json.loads(payload)
            del legacy["learning_plan"], legacy["hint_count"]
            db.execute("UPDATE sessions SET payload=? WHERE id=?", (json.dumps(legacy), before.id))

        self.bot = TutorBot(TelegramTutorService(self.store, self.model))
        self.assertEqual(self.send(1, 2, "/current"), before.last_question)
        self.assertIn("знаменателя", self.send(1, 3, "не знаю"))
        self.assertIn("в знаменателе", self.send(1, 4, "3"))
        after = self.session(1)
        self.assertEqual(after.id, before.id)
        self.assertEqual(after.turn_count, 2)
        self.assertIsNotNone(after.learning_plan)

    def test_provider_failure_preserves_turn_and_user_can_retry(self):
        self.send(1, 1, "/task 1")
        self.model.complete_json.side_effect = ProviderError("private detail")
        result = self.send(1, 2, "/hint")
        self.assertIn("недоступен", result)
        self.assertNotIn("private detail", result)
        self.assertEqual(self.session(1).turn_count, 0)
        self.model.complete_json.side_effect = self.complete_json
        self.assertEqual(self.send(1, 3, "/hint"), QUESTION)
        self.assertEqual(self.session(1).turn_count, 1)

    def test_unacknowledged_tutor_turn_is_replayed_from_receipt(self):
        self.send(1, 1, "/task 1")
        session = self.session(1)
        text = "Попробую преобразовать числитель"
        self.bot.tutor.reply(session.id, text=text, expected_version=0, request_id="telegram-1-2")
        self.model.reset_mock()
        self.assertEqual(self.send(1, 2, text), QUESTION)
        self.assertEqual(self.session(1).turn_count, 1)
        self.model.complete_json.assert_not_called()

    def test_tutor_varies_help_and_switches_approach_for_a_stuck_student(self):
        self.bot = TutorBot(TelegramTutorService(self.store, self.model))
        self.send(1, 1, "/task 1")
        first = self.send(1, 2, "/hint")
        easier = self.send(1, 3, "никакую, намекни")
        alternate = self.send(1, 4, "а ещё как можно это решить, намекни")
        self.assertIn("числителе", first)
        self.assertIn("под корнем", easier)
        self.assertIn("отношение приращений", alternate)
        self.assertEqual(len({first, easier, alternate}), 3)
        self.assertEqual(self.send(1, 5, "/current"), alternate)
        self.assertIn("Я здесь", self.send(1, 6, "эй"))
        session = self.session(1)
        self.assertEqual(session.turn_count, 3)
        self.assertEqual(session.completed_steps, [])
        self.send(1, 7, "/task 2")
        self.assertIn("знаменателя", self.send(1, 8, "не знаю, помоги"))
        self.assertIn("разность значений", self.send(1, 9, "другим способом"))
        self.model.complete_json.assert_not_called()

    def test_tutor_replaces_repeated_or_rejected_questions_for_custom_tasks(self):
        self.bot = TutorBot(TelegramTutorService(self.store, self.model))
        self.send(1, 1, "/new Найти производную функции f(x) = x².")
        self.assertEqual(self.send(1, 2, "Я вспомнил определение производной"), QUESTION)
        different = self.send(1, 3, "другой вопрос")
        self.model.complete_json.side_effect = lambda system, context: {"question": "x = 4?"}
        simpler = self.send(1, 4, "не знаю, помоги")
        self.assertNotEqual(different, QUESTION)
        self.assertNotEqual(simpler, different)
        self.assertNotIn("x = 4", simpler)
        self.assertEqual(self.session(1).messages[-1].content, simpler)

    def test_student_answer_continues_the_current_method(self):
        self.bot = TutorBot(TelegramTutorService(self.store, self.model))
        self.send(1, 1, "/task 2")
        self.send(1, 2, "никакую, намекни")
        self.assertIn("в знаменателе", self.send(1, 3, "3"))
        self.assertIn("Квадраты", self.send(1, 4, "При подстановке тройки получается ноль, дальше не знаю."))

        self.send(2, 1, "/task 2")
        self.send(2, 2, "другим способом")
        self.assertIn("производную найденной функции", self.send(2, 3, "Это функция f(x) = x²."))
        self.assertIn("производную этой функции", self.send(2, 4, "В точке x = 3."))

        self.send(3, 1, "/task 1")
        self.send(3, 2, "не знаю, помоги")
        self.assertIn("в числителе", self.send(3, 3, "Под корнем единица."))
        self.assertIn("того же значения", self.send(3, 4, "В числителе ноль."))

        calls = self.model.complete_json.call_args_list
        self.assertEqual([call.args[0] for call in calls], [prompts.ASSESS] * 6)
        self.assertIn("дальше не знаю", calls[1].args[1]["student"])
        self.assertFalse(calls[1].args[1]["hint"])
        self.assertEqual(calls[2].args[1]["student"], "Это функция f(x) = x².")
        self.assertFalse(calls[2].args[1]["hint"])

    def test_rejected_question_after_an_incorrect_answer_asks_for_reasoning(self):
        self.bot = TutorBot(TelegramTutorService(self.store, self.model))
        self.send(1, 1, "/task 2")
        self.send(1, 2, "другим способом")

        def reject(system, context):
            if system == prompts.GUIDE:
                return {"question": "x = 4?"}
            return {**self.complete_json(system, context), "quality": "incorrect"}

        self.model.complete_json.side_effect = reject
        question = self.send(1, 3, "Это синус.")
        self.assertIn("Как ты получил свой ответ", question)
        self.assertNotIn("производную", question)

    def test_generate_starts_a_new_exercise_with_topic_specific_hints(self):
        self.bot = TutorBot(TelegramTutorService(self.store, self.model))
        for chat, (topic, guide, hint) in enumerate((
            ("пределы", "limit-", "если"),
            ("производные", "derivative-polynomial", "дифференцирования"),
            ("интеграл", "integral-polynomial", "первообразной"),
        ), start=1):
            with self.subTest(topic=topic):
                reply = self.send(chat, 1, f"/generate {topic}")
                session = self.session(chat)
                exercise = find_exercise(session.task)
                self.assertTrue(exercise.guide.startswith(guide))
                self.assertTrue(reply.startswith(session.task + "\n\n"))
                self.assertIn(hint, self.send(chat, 2, "/hint"))
                self.send(chat, 3, f"/generate {topic}")
                self.assertNotEqual(self.session(chat).task, session.task)
        self.model.complete_json.assert_not_called()

    def test_generate_handles_missing_and_unknown_topics_and_replayed_updates(self):
        update = make_update(1, 1, "/generate")
        first = self.bot.response(update)
        session = self.session(1)
        self.assertIsNotNone(find_exercise(session.task))
        self.assertEqual(self.bot.response(update), first)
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
        exercise = generate_exercise("интегралы")
        with patch.object(client, "_call") as call:
            client.send(12, exercise.statement + "\n\nКак начнёшь?")
        method, data = call.call_args.args
        self.assertEqual(method, "sendRichMessage")
        self.assertIn(f"$${exercise.latex}$$", data["rich_message"]["markdown"])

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
