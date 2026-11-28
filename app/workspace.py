"""SQLite repository for accounts and their learning workspaces."""

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing
from uuid import uuid4

from app.learning_plan import make_plan
from app.models import Session, now
from app.scenarios import DEMO_SCENARIOS, SCENARIOS
from app.store import Conflict, NotFound


SESSION_SECONDS = 14 * 24 * 60 * 60
THEMES = {"light", "paper", "dark", "night", "system"}


class Unauthorized(Exception):
    pass


class LoginLimit(Exception):
    pass


def _password(value, salt):
    return hashlib.scrypt(value.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024**2)


def _token_hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def clean(value, maximum, minimum=0):
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum or "\x00" in value:
        raise ValueError("Проверьте длину и формат заполненных полей")
    return value.strip()


def _public(row):
    return {key: row[key] for key in ("id", "name", "email", "theme")}


class WorkspaceStore:
    def __init__(self, store):
        self.store = store
        with closing(self._connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
                    salt BLOB NOT NULL, password BLOB NOT NULL, theme TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS account_tokens (
                    token_hash TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id), expires INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS account_tokens_expiry ON account_tokens(expires);
                CREATE TABLE IF NOT EXISTS login_limits (
                    bucket TEXT PRIMARY KEY, deadline INTEGER NOT NULL, attempts INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS study_folders (
                    id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id),
                    parent_id TEXT REFERENCES study_folders(id), name TEXT NOT NULL, topic TEXT NOT NULL,
                    catalog_topic TEXT NOT NULL, material TEXT NOT NULL, free INTEGER NOT NULL, created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS study_folders_owner ON study_folders(account_id, parent_id);
                CREATE TABLE IF NOT EXISTS workspace_chats (
                    session_id TEXT PRIMARY KEY REFERENCES sessions(id), folder_id TEXT NOT NULL REFERENCES study_folders(id),
                    title TEXT NOT NULL, study_topic TEXT NOT NULL, review_key TEXT UNIQUE, review_text TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS workspace_chats_folder ON workspace_chats(folder_id, created_at);
                CREATE TABLE IF NOT EXISTS workspace_check_offers (
                    session_id TEXT NOT NULL REFERENCES workspace_chats(session_id), episode INTEGER NOT NULL,
                    decision TEXT NOT NULL, work_id TEXT,
                    PRIMARY KEY(session_id, episode)
                );
            """)

    def _connect(self):
        db = self.store._connect()
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def email(value):
        email = clean(value, 254, 3).casefold()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            raise ValueError("Укажите корректный адрес электронной почты")
        return email

    def register(self, name, email, password):
        email = self.email(email)
        name = clean(name, 48, 1)
        if not isinstance(password, str) or not 8 <= len(password) <= 128:
            raise ValueError("Пароль должен содержать от 8 до 128 символов")
        account_id, salt = str(uuid4()), secrets.token_bytes(16)
        digest = _password(password, salt)
        with closing(self._connect()) as db, db:
            return self._session(db, self._insert_account(db, account_id, email, name, salt, digest))

    @staticmethod
    def _insert_account(db, account_id, email, name, salt, digest):
        cursor = db.execute("INSERT INTO accounts VALUES (?, ?, ?, ?, ?, 'light') ON CONFLICT(email) DO NOTHING",
                            (account_id, email, name, salt, digest))
        if not cursor.rowcount:
            raise Conflict("Аккаунт с таким адресом уже существует")
        db.execute("INSERT INTO study_folders VALUES (?, ?, NULL, ?, '', '', '', 1, ?)",
                   (str(uuid4()), account_id, "Свободные чаты", now()))
        return db.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()

    def demo(self):
        account_id = str(uuid4())
        with closing(self._connect()) as db, db:
            account = self._insert_account(db, account_id, f"demo-{account_id}@example.invalid",
                                           "Демонстрационный аккаунт", secrets.token_bytes(16), secrets.token_bytes(64))
            self._seed_scenarios(db, account_id)
            return self._session(db, account)

    def create_test_account(self, name, email, password):
        account_id, salt = str(uuid4()), secrets.token_bytes(16)
        digest = _password(password, salt)
        with closing(self._connect()) as db, db:
            account = self._insert_account(db, account_id, self.email(email), clean(name, 48, 1), salt, digest)
            self._seed_scenarios(db, account_id)
            return _public(account)

    def _seed_scenarios(self, db, account_id):
        for scenario in SCENARIOS:
            scenario_id = scenario["id"]
            if scenario_id not in DEMO_SCENARIOS:
                continue
            catalog = DEMO_SCENARIOS[scenario_id]
            folder_id = str(uuid4())
            db.execute("INSERT INTO study_folders VALUES (?, ?, NULL, ?, ?, ?, '', 0, ?)",
                       (folder_id, account_id, scenario["title"], scenario["topic"], catalog, now()))
            topic = {"catalog_topic": catalog, "topic": scenario["topic"]}
            task = scenario["task"]
            session = Session(id=str(uuid4()), scenario_id=scenario_id, task=task, difficulty=1,
                              learning_plan=make_plan(task), hint_count=0, task_display=scenario.get("task_display", ""))
            self.store.insert_session(db, session, {"folder_id": folder_id, "title": scenario["title"],
                                                    "study_topic": topic_key(topic)})

    def throttle(self, bucket, maximum):
        current = int(time.time())
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM login_limits WHERE deadline<=?", (current,))
            row = db.execute("SELECT attempts FROM login_limits WHERE bucket=?", (bucket,)).fetchone()
            if row and row["attempts"] >= maximum:
                raise LoginLimit("Слишком много попыток. Повторите через несколько минут.")
            db.execute("""INSERT INTO login_limits VALUES (?, ?, 1)
                ON CONFLICT(bucket) DO UPDATE SET attempts=attempts+1""", (bucket, current + 300))

    def login(self, email, password):
        email = self.email(email)
        if not isinstance(password, str) or not 1 <= len(password) <= 128:
            raise Unauthorized("Неверная почта или пароль")
        with closing(self._connect()) as db, db:
            row = db.execute("SELECT * FROM accounts WHERE email=?", (email,)).fetchone()
            digest = _password(password, row["salt"] if row else bytes(16))
            if not hmac.compare_digest(digest, row["password"] if row else bytes(64)) or row is None:
                raise Unauthorized("Неверная почта или пароль")
            return self._session(db, row)

    @staticmethod
    def _session(db, row):
        token = secrets.token_urlsafe(32)
        current = int(time.time())
        db.execute("DELETE FROM account_tokens WHERE expires<=?", (current,))
        db.execute("INSERT INTO account_tokens VALUES (?, ?, ?)", (_token_hash(token), row["id"], current + SESSION_SECONDS))
        return _public(row), token

    def account(self, token):
        if not token or len(token) != 43 or not re.fullmatch(r"[A-Za-z0-9_-]+", token):
            raise Unauthorized("Войдите в аккаунт")
        with closing(self._connect()) as db:
            row = db.execute("""SELECT a.* FROM accounts a JOIN account_tokens t ON a.id=t.account_id
                WHERE t.token_hash=? AND t.expires>?""", (_token_hash(token), int(time.time()))).fetchone()
        if row is None:
            raise Unauthorized("Войдите в аккаунт")
        return _public(row)

    def logout(self, token):
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM account_tokens WHERE token_hash=?", (_token_hash(token),))

    def settings(self, account_id, name, theme):
        name = clean(name, 48, 1)
        if not isinstance(theme, str) or theme not in THEMES:
            raise ValueError("Выберите оформление")
        with closing(self._connect()) as db, db:
            db.execute("UPDATE accounts SET name=?, theme=? WHERE id=?", (name, theme, account_id))
            return _public(db.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone())

    def folder(self, account_id, folder_id):
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM study_folders WHERE account_id=? AND id=?", (account_id, folder_id)).fetchone()
        if row is None:
            raise NotFound("Тема не найдена")
        return dict(row)

    def create_folder(self, account_id, *, name, topic, catalog_topic, material="", parent_id=None):
        name = clean(name, 72, 1)
        topic = clean(topic, 140, 2)
        material = clean(material, 6000)
        if parent_id is not None:
            raise ValueError("Создайте отдельную тему")
        folder_id = str(uuid4())
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO study_folders VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)",
                       (folder_id, account_id, parent_id, name, topic, catalog_topic, material, now()))
        return self.folder(account_id, folder_id)

    def folders(self, account_id):
        with closing(self._connect()) as db:
            rows = db.execute("""SELECT f.id, f.parent_id, f.name, f.topic, f.catalog_topic, f.free, f.created_at,
                (SELECT count(*) FROM workspace_chats c WHERE c.folder_id=f.id) AS chat_count,
                (SELECT count(*) FROM study_folders s WHERE s.parent_id=f.id) AS folder_count
                FROM study_folders f WHERE f.account_id=? ORDER BY f.free DESC, f.created_at, f.id""", (account_id,)).fetchall()
        return [dict(row) for row in rows]

    def chats(self, folder_id):
        with closing(self._connect()) as db:
            rows = db.execute("""SELECT c.session_id AS id, COALESCE(NULLIF(c.title, 'Новый чат'),
                    NULLIF(json_extract(s.payload, '$.subtopic'), ''), c.title) AS title,
                    c.created_at, json_extract(s.payload, '$.status') AS status
                FROM workspace_chats c JOIN sessions s ON s.id=c.session_id WHERE c.folder_id=?
                ORDER BY c.created_at DESC, c.session_id""", (folder_id,)).fetchall()
        return [dict(row) for row in rows]

    def chat(self, account_id, chat_id):
        with closing(self._connect()) as db:
            row = db.execute("""SELECT c.* FROM workspace_chats c JOIN study_folders f ON f.id=c.folder_id
                WHERE f.account_id=? AND c.session_id=?""", (account_id, chat_id)).fetchone()
        if row is None:
            raise NotFound("Чат не найден")
        return dict(row)

    def owns_session(self, chat_id):
        with closing(self._connect()) as db:
            return db.execute("SELECT 1 FROM workspace_chats WHERE session_id=?", (chat_id,)).fetchone() is not None

    def topic_stats(self, account_id):
        with closing(self._connect()) as db:
            rows = db.execute("""SELECT c.study_topic AS topic, count(*) AS chats,
                sum((json_extract(s.payload, '$.status')='completed') + (SELECT count(*)
                    FROM json_each(s.payload, '$.previous_exercises') e
                    WHERE json_extract(e.value, '$.evidence.verified')=1)) AS solved
                FROM workspace_chats c JOIN study_folders f ON f.id=c.folder_id JOIN sessions s ON s.id=c.session_id
                WHERE f.account_id=? AND c.review_key IS NULL GROUP BY c.study_topic""", (account_id,)).fetchall()
        return [dict(row) for row in rows]

    def find_review(self, review_key):
        with closing(self._connect()) as db:
            row = db.execute("SELECT session_id FROM workspace_chats WHERE review_key=?", (review_key,)).fetchone()
        return row["session_id"] if row else None

    def practice_sessions(self, folder, exclude=""):
        with closing(self._connect()) as db:
            rows = db.execute("""SELECT s.payload FROM workspace_chats c JOIN sessions s ON s.id=c.session_id
                JOIN study_folders f ON f.id=c.folder_id
                WHERE f.account_id=? AND c.study_topic=? AND f.free=0 AND c.session_id<>? AND c.review_key IS NULL
                ORDER BY c.created_at DESC, c.session_id LIMIT 24""",
                (folder["account_id"], topic_key(folder), exclude)).fetchall()
        return [self.store._decode(row["payload"]) for row in rows]

    def activity(self, account_id, start):
        with closing(self._connect()) as db:
            rows = db.execute("""WITH owned AS (
                    SELECT f.id, f.name, s.payload FROM study_folders f
                    JOIN workspace_chats c ON c.folder_id=f.id JOIN sessions s ON s.id=c.session_id
                    WHERE f.account_id=? AND f.free=0
                ), messages AS (
                    SELECT o.id,o.name,m.value FROM owned o,json_each(o.payload, '$.messages') m
                    UNION ALL
                    SELECT o.id,o.name,m.value FROM owned o,json_each(o.payload, '$.previous_exercises') e,
                        json_each(e.value, '$.messages') m
                ) SELECT id,name,substr(json_extract(value, '$.created_at'),1,10) AS date,count(*) AS turns
                    FROM messages WHERE json_extract(value, '$.role')='user' AND date>=?
                    GROUP BY id,name,date ORDER BY date,name""", (account_id, start)).fetchall()
        return [dict(row) for row in rows]

    def offer(self, chat_id, episode):
        with closing(self._connect()) as db:
            row = db.execute("SELECT decision, work_id FROM workspace_check_offers WHERE session_id=? AND episode=?",
                             (chat_id, episode)).fetchone()
        return dict(row) if row else None

    def decide_offer(self, chat_id, episode, decision, version):
        with closing(self._connect()) as db, db:
            db.execute("""INSERT INTO workspace_check_offers
                SELECT id, ?, ?, NULL FROM sessions WHERE id=? AND version=?
                ON CONFLICT(session_id, episode) DO NOTHING""", (episode, decision, chat_id, version))
            row = db.execute("SELECT decision, work_id FROM workspace_check_offers WHERE session_id=? AND episode=?",
                             (chat_id, episode)).fetchone()
            if row is None:
                raise Conflict("Чат изменился. Обновите предложение.")
            return dict(row)

    def link_offer(self, chat_id, episode, work_id):
        with closing(self._connect()) as db, db:
            db.execute("UPDATE workspace_check_offers SET work_id=? WHERE session_id=? AND episode=?",
                       (work_id, chat_id, episode))


def topic_key(folder):
    return folder["catalog_topic"] if folder["catalog_topic"] != "custom" else folder["topic"].casefold()
