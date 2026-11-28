"""Route private Telegram chats to the existing tutor service."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace

from app.gigachat import ProviderError, ProviderFormatError
from app.scenarios import SCENARIOS
from app.service import TutorService
from app.store import Conflict, NotFound
from telegram_bot.dialogue import support_request
from telegram_bot.topic_store import TopicState
from telegram_bot.topics import EXAMPLE_HEADING, Topics, hint_text, lesson_question


HELP = (
    "Я Шаг, тьютор по высшей математике. Буду помогать вопросами по ходу решения.\n\n"
    "/newtopic — новая тема с материалами\n"
    "/topics — открыть сохранённую тему\n"
    "/tasks — выбрать готовую задачу\n"
    "/generate — сгенерировать новую задачу\n"
    "/new — начать свою задачу\n"
    "/hint — получить более простой вопрос\n"
    "/current — вернуться к текущему занятию\n\n"
    "Пиши свои рассуждения обычными сообщениями. Если застрял, напиши «намекни» или «как ещё можно начать?». "
    "Условие первой задачи можно прислать сразу."
)
HINT_TEXT = "Помоги упростить текущий вопрос."
NO_SESSION = "Начни занятие через /tasks или /generate либо пришли условие своей задачи."


@dataclass(frozen=True)
class ChatState:
    session_id: str | None = None
    version: int = 0
    awaiting_task: bool = False
    last_message_id: int | None = None
    last_reply: str | None = None


class TutorBot:
    def __init__(self, tutor: TutorService, download_material=None):
        self.tutor = tutor
        self.topics = Topics(tutor, download_material)
        self.db_path = tutor.store.path
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS telegram_chats (
                    chat_id INTEGER PRIMARY KEY,
                    session_id TEXT,
                    version INTEGER NOT NULL,
                    awaiting_task INTEGER NOT NULL,
                    last_message_id INTEGER NOT NULL,
                    last_reply TEXT NOT NULL
                )
            """)

    def response(self, update: dict) -> tuple[int, str] | None:
        message = update.get("message", {})
        chat = message.get("chat", {})
        if chat.get("type") != "private":
            return None

        chat_id = chat["id"]
        message_id = message["message_id"]
        with closing(sqlite3.connect(self.db_path)) as db:
            row = db.execute("""
                SELECT session_id, version, awaiting_task, last_message_id, last_reply
                FROM telegram_chats WHERE chat_id = ?
            """, (chat_id,)).fetchone()
            topic = self.topics.repo.read_state(db, chat_id)

        state = ChatState(*row) if row else ChatState()
        if state.last_message_id == message_id and state.last_reply is not None:
            return chat_id, state.last_reply

        text = message.get("text", "").strip()
        request_id = f"telegram-{chat_id}-{message_id}"
        try:
            in_topic = self.topics.respond(chat_id, topic, message, text, request_id)
            if in_topic is not None:
                topic, reply = in_topic
            else:
                state, reply = self._respond(state, text, request_id)
                command = text.split(maxsplit=1)[0].split("@", 1)[0].lower() if text.startswith("/") else ""
                if command in {"/tasks", "/task", "/generate", "/new"}:
                    topic = TopicState()
        except ProviderFormatError:
            reply = "GigaChat ответил, но вопрос не прошёл проверку. Попробуй переформулировать свой шаг или отправь /hint."
        except ProviderError:
            reply = "GigaChat сейчас недоступен. Попробуй отправить сообщение или команду ещё раз."
        except NotFound:
            if topic.folder_id:
                topic, reply = TopicState(), "Это занятие недоступно. Открой тему через /topics."
            else:
                state, reply = ChatState(), "Это занятие недоступно. " + NO_SESSION
        except ValueError as error:
            reply = str(error)

        # Keep the original version until the tutor's response and the chat state are saved.
        # The tutor can then replay the same request after a restart without adding a turn.
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("""
                INSERT INTO telegram_chats VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    session_id = excluded.session_id, version = excluded.version,
                    awaiting_task = excluded.awaiting_task, last_message_id = excluded.last_message_id,
                    last_reply = excluded.last_reply
            """, (chat_id, state.session_id, state.version, state.awaiting_task, message_id, reply))
            self.topics.repo.save_state(db, chat_id, topic)

        return chat_id, reply

    def _respond(self, state: ChatState, text: str, request_id: str) -> tuple[ChatState, str]:
        if not text:
            return state, "Пришли условие задачи или свой шаг текстом."

        if text.startswith("/"):
            command, *arguments = text.split(maxsplit=1)
            command = command.split("@", 1)[0].lower()
            argument = arguments[0].strip() if arguments else ""
            if command in {"/start", "/help"}:
                return state, HELP
            if command in {"/tasks", "/task"}:
                return self._choose_task(state, argument if command == "/task" else "")
            if command == "/generate":
                try:
                    previous = self.tutor.store.get(state.session_id).task if state.session_id else ""
                except NotFound:
                    previous = ""
                exercise = self.topics.generate(argument, previous)
                updated, reply = self._begin(task=exercise.task, show_task=True)
                return updated, f"{EXAMPLE_HEADING}\n\n{reply}"
            if command == "/new":
                if argument:
                    return self._begin(task=argument)
                return replace(state, awaiting_task=True), "Пришли полное условие своей задачи одним сообщением."
            if command == "/current":
                if not state.session_id:
                    return state, NO_SESSION
                session = self.tutor.store.get(state.session_id).public()
                return replace(state, awaiting_task=False, version=session["version"]), self._question(session)
            if command == "/hint":
                return self._hint(state, HINT_TEXT, request_id)
            return state, "Доступные команды можно посмотреть через /help."

        request = support_request(text)
        if request == "check-in":
            if state.session_id and not state.awaiting_task:
                return state, "Я здесь. Напиши, на каком шаге застрял, или отправь «намекни»."
            return state, "Я здесь. " + NO_SESSION
        if state.awaiting_task or not state.session_id:
            return self._begin(task=text)
        if request:
            return self._hint(state, text, request_id)
        return self._turn(state, text, request_id)

    def _hint(self, state: ChatState, text: str, request_id: str) -> tuple[ChatState, str]:
        if state.awaiting_task:
            return state, "Сначала пришли условие новой задачи или вернись к предыдущей через /current."
        if state.session_id and text == HINT_TEXT:
            text = hint_text(self.tutor.store.get(state.session_id), state.version, HINT_TEXT)
        return self._turn(state, text, request_id, hint=True)

    def _choose_task(self, state: ChatState, choice: str) -> tuple[ChatState, str]:
        options = {str(number): scenario for number, scenario in enumerate(SCENARIOS, start=1)}
        if not choice:
            tasks = [f"/task {number} — {scenario['title']}" for number, scenario in options.items()]
            tasks.append("/generate — новая задача на тренировку")
            return state, "Выбери задачу. Например, отправь /task 1.\n\n" + "\n".join(tasks)
        scenario = options.get(choice)
        if scenario is None:
            return state, "Выбери номер из списка /tasks. Например, /task 1."
        return self._begin(scenario_id=scenario["id"])

    def _begin(
        self, *, task: str | None = None, scenario_id: str | None = None, show_task: bool = False,
    ) -> tuple[ChatState, str]:
        session = self.tutor.create(task=task, scenario_id=scenario_id)
        question = self._question(session)
        if scenario_id or show_task:
            question = session["task"] + "\n\n" + question
        return ChatState(session_id=session["id"], version=session["version"]), question

    def _turn(self, state: ChatState, text: str, request_id: str, hint: bool = False) -> tuple[ChatState, str]:
        if not state.session_id:
            return state, NO_SESSION
        try:
            session = self.tutor.reply(
                state.session_id, text=text, request_id=request_id, expected_version=state.version, hint=hint,
            )
        except Conflict as error:
            session = self.tutor.store.get(state.session_id).public()
            if session["status"] == "completed":
                reply = self._question(session)
            else:
                reply = str(error)
            return replace(state, version=session["version"]), reply
        return replace(state, version=session["version"]), self._question(session)

    @staticmethod
    def _question(session: dict) -> str:
        if session["status"] == "completed":
            return "Занятие завершено.\n\nСледующая задача: /tasks, /generate или /new."
        return lesson_question(session)
