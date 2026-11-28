"""SQLite persistence with optimistic concurrency and atomic complete turns."""

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from app.models import Message, Session


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class Store:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, version INTEGER NOT NULL, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS receipts (session_id TEXT NOT NULL, request_id TEXT NOT NULL, fingerprint TEXT NOT NULL, response TEXT NOT NULL, PRIMARY KEY(session_id, request_id), FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE)")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @staticmethod
    def _decode(payload: str) -> Session:
        data = json.loads(payload)
        data["messages"] = [Message(**message) for message in data["messages"]]
        return Session(**data)

    def create(self, session: Session, workspace: dict | None = None) -> None:
        with closing(self._connect()) as db, db:
            self.insert_session(db, session, workspace)

    @staticmethod
    def insert_session(db, session: Session, workspace: dict | None = None) -> None:
        db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (session.id, session.version, json.dumps(asdict(session), ensure_ascii=False)))
        if workspace is not None:
            cursor = db.execute("""INSERT INTO workspace_chats VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(review_key) DO NOTHING""", (session.id, workspace["folder_id"], workspace["title"],
                workspace["study_topic"], workspace.get("review_key"), workspace.get("review_text"), session.created_at))
            if not cursor.rowcount:
                raise Conflict("Разбор уже открыт")

    def get(self, session_id: str) -> Session:
        with closing(self._connect()) as db:
            row = db.execute("SELECT payload FROM sessions WHERE id=?", (session_id,)).fetchone()
        if row is None:
            raise NotFound("Занятие не найдено")
        return self._decode(row[0])

    def receipt(self, session_id: str, request_id: str, fingerprint: str) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute("SELECT fingerprint,response FROM receipts WHERE session_id=? AND request_id=?", (session_id, request_id)).fetchone()
        if row is None:
            return None
        if row[0] != fingerprint:
            raise Conflict("request_id уже использован с другим сообщением")
        return json.loads(row[1])

    def save_turn(self, session: Session, expected_version: int, request_id: str, fingerprint: str, response: dict) -> None:
        with closing(self._connect()) as db, db:
            cursor = db.execute("UPDATE sessions SET version=?,payload=? WHERE id=? AND version=?", (
                session.version, json.dumps(asdict(session), ensure_ascii=False), session.id, expected_version))
            if cursor.rowcount != 1:
                raise Conflict("Занятие изменилось; обновите его перед следующим сообщением")
            db.execute("INSERT INTO receipts VALUES (?,?,?,?)", (
                session.id, request_id, fingerprint, json.dumps(response, ensure_ascii=False)))

