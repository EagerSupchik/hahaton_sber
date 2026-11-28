"""Topic ownership and learning evidence for private Telegram chats."""

import json
from contextlib import closing
from dataclasses import asdict, dataclass
from secrets import token_bytes
from uuid import NAMESPACE_URL, uuid5

from app.models import now
from app.store import NotFound
from app.workspace import WorkspaceStore, clean


MATERIAL_LIMIT = 6000


@dataclass(frozen=True)
class TopicState:
    mode: str = ""
    folder_id: str | None = None
    lesson_id: str | None = None
    lesson_version: int = 0
    practice_id: str | None = None
    practice_version: int = 0
    exercise_id: str | None = None


class TopicStore(WorkspaceStore):
    def __init__(self, store):
        super().__init__(store)
        with closing(self._connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS telegram_topic_state (
                    chat_id INTEGER PRIMARY KEY, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS telegram_material_requests (
                    request_id TEXT PRIMARY KEY
                );
                CREATE TABLE IF NOT EXISTS telegram_lesson_focus (
                    session_id TEXT PRIMARY KEY REFERENCES sessions(id), question TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS telegram_lesson_solutions (
                    session_id TEXT PRIMARY KEY REFERENCES sessions(id), payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS telegram_topic_answers (
                    request_id TEXT PRIMARY KEY, folder_id TEXT NOT NULL REFERENCES study_folders(id),
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS telegram_topic_answers_folder ON telegram_topic_answers(folder_id);
            """)

    @staticmethod
    def owner(chat_id: int) -> str:
        return f"telegram:{chat_id}"

    @staticmethod
    def read_state(db, chat_id: int) -> TopicState:
        row = db.execute("SELECT payload FROM telegram_topic_state WHERE chat_id=?", (chat_id,)).fetchone()
        return TopicState(**json.loads(row[0])) if row else TopicState()

    @staticmethod
    def save_state(db, chat_id: int, state: TopicState) -> None:
        db.execute("""INSERT INTO telegram_topic_state VALUES (?, ?) ON CONFLICT(chat_id)
            DO UPDATE SET payload=excluded.payload""", (chat_id, json.dumps(asdict(state))))

    def create(self, owner: str, name: str, topic: str, catalog_topic: str, request_id: str) -> dict:
        name, topic = clean(name, 72, 2), clean(topic, 140, 2)
        folder_id = str(uuid5(NAMESPACE_URL, f"shag:{owner}:{request_id}"))
        with closing(self._connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO accounts VALUES (?, ?, ?, ?, ?, ?)",
                       (owner, f"{owner.split(':')[1]}@telegram.invalid", "Telegram", token_bytes(16),
                        token_bytes(64), "system"))
            db.execute("INSERT OR IGNORE INTO study_folders VALUES (?, ?, NULL, ?, ?, ?, '', 0, ?)",
                       (folder_id, owner, name, topic, catalog_topic, now()))
        return self.folder(owner, folder_id)

    def add_material(self, owner: str, folder_id: str, text: str, request_id: str) -> None:
        text = clean(text, MATERIAL_LIMIT, 1)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM telegram_material_requests WHERE request_id=?", (request_id,)).fetchone():
                return
            folder = db.execute("SELECT material FROM study_folders WHERE account_id=? AND id=?",
                                (owner, folder_id)).fetchone()
            if folder is None:
                raise NotFound("Тема не найдена")
            combined = "\n\n".join(part for part in (folder["material"], text) if part)
            if len(combined) > MATERIAL_LIMIT:
                raise ValueError(f"В теме помещается до {MATERIAL_LIMIT} символов материалов. Пришли более короткий отрывок.")
            db.execute("UPDATE study_folders SET material=? WHERE account_id=? AND id=?", (combined, owner, folder_id))
            db.execute("INSERT INTO telegram_material_requests VALUES (?)", (request_id,))

    def set_focus(self, session_id: str, question: str, solution: dict) -> None:
        with closing(self._connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO telegram_lesson_focus VALUES (?, ?)", (session_id, question))
            if solution:
                db.execute("INSERT OR IGNORE INTO telegram_lesson_solutions VALUES (?, ?)",
                           (session_id, json.dumps(solution, ensure_ascii=False)))

    def focus(self, session_id: str) -> str:
        with closing(self._connect()) as db:
            row = db.execute("SELECT question FROM telegram_lesson_focus WHERE session_id=?", (session_id,)).fetchone()
        return row["question"] if row else ""

    def solution(self, session_id: str) -> dict:
        with closing(self._connect()) as db:
            row = db.execute("SELECT payload FROM telegram_lesson_solutions WHERE session_id=?", (session_id,)).fetchone()
        return json.loads(row["payload"]) if row else {}

    def recent_formulas(self, folder_id: str) -> list[str]:
        with closing(self._connect()) as db:
            rows = db.execute("""SELECT json_extract(s.payload, '$.task') AS task
                FROM workspace_chats c JOIN sessions s ON s.id=c.session_id
                WHERE c.folder_id=? ORDER BY c.created_at DESC, c.session_id LIMIT 6""", (folder_id,)).fetchall()
        return [row["task"].splitlines()[-1] for row in rows if row["task"]]

    def record_answer(self, folder_id: str, request_id: str, **evidence) -> None:
        with closing(self._connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO telegram_topic_answers VALUES (?, ?, ?)",
                       (request_id, folder_id, json.dumps(evidence, ensure_ascii=False)))

    def answers(self, folder_id: str) -> list[dict]:
        with closing(self._connect()) as db:
            rows = db.execute("SELECT payload FROM telegram_topic_answers WHERE folder_id=? ORDER BY rowid DESC LIMIT 8",
                              (folder_id,)).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def practice_evidence(self, learner: str, practice_id: str, index: int) -> dict:
        with closing(self._connect()) as db:
            row = db.execute("SELECT payload FROM assessment_runs WHERE learner=? AND id=?",
                             (learner, practice_id)).fetchone()
        if row is None:
            raise NotFound("Практическая работа не найдена")
        state = json.loads(row["payload"])
        return {"task": state["exercises"][index]["task"][:450], "grade": state["grades"][index]}
