"""Interface-independent orchestration and atomic journal for a limits assessment."""

import hashlib
import json
import re
import sqlite3
import threading
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from app.assessment_grading import grade_submission
from app.assessment_tasks import Exercise, generate_exercises
from app.dialogue_security import contains_control, is_extraction_request, is_off_topic
from app.generated_content import ASSESSMENT_FORMATS, generate_course_exercises, validate_selection
from app.mastery import ExerciseEvidence, MasteryPolicy, assess_mastery, task_key
from app.models import Session, now
from app.pedagogy import normalized
from app.scaffolding import asks_for_simplification, dialogue_intent
from app.store import Conflict, NotFound


HELP = re.compile(
    r"^(?:помоги|подскажи|как (?:решить|вычислить)|мож(?:ешь|ете).{0,24}(?:помочь|подсказать))"
    r"|\b(?:дай|покажи|хочу|можно|нужна)\s+(?:мне\s+)?подсказк"
)
START_HELP = re.compile(
    r"(?:как (?:начать|подступиться)(?: (?:решение|решать|эту задачу))?|"
    r"с чего начать(?: решение)?|какой (?:мой |будет )?(?:первый|следующий) шаг|"
    r"что (?:мне )?делать дальше)(?:,? если [^?!.=→]{1,100})?[?!.]?"
)
RECOMMENDATIONS = {
    "rational": "Повтори разложение на множители и условия сокращения в проколотой окрестности.",
    "radical": "Повтори область определения и эквивалентные преобразования выражений с корнями.",
    "trigonometric": "Повтори нормировку аргумента и условия применения тригонометрических пределов.",
    "remarkable": "Повтори совместное поведение основания и показателя в замечательных пределах.",
}


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _fingerprint(value):
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


class AssessmentService:
    """Call only from a trusted server adapter that has already resolved the learner."""

    def __init__(self, db_path: str, client, *, policy: MasteryPolicy | None = None, question_count: int = 3):
        if type(question_count) is not int or not 1 <= question_count <= 9:
            raise ValueError("Число заданий должно быть от 1 до 9")
        self.db_path = db_path
        self.client = client
        self.policy = policy or MasteryPolicy()
        self.question_count = question_count
        self._locks = [threading.Lock() for _ in range(32)]
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS assessment_evidence (
                    id TEXT PRIMARY KEY, learner TEXT NOT NULL, version INTEGER NOT NULL, payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS assessment_evidence_learner ON assessment_evidence(learner);
                CREATE TABLE IF NOT EXISTS assessment_runs (
                    id TEXT PRIMARY KEY, learner TEXT NOT NULL, evidence_version TEXT NOT NULL,
                    version INTEGER NOT NULL, payload TEXT NOT NULL,
                    UNIQUE(learner, evidence_version)
                );
                CREATE TABLE IF NOT EXISTS assessment_receipts (
                    learner TEXT NOT NULL, request_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
                    response TEXT NOT NULL, PRIMARY KEY(learner, request_id)
                );
            """)

    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _learner(learner):
        if not isinstance(learner, str) or not learner.strip() or len(learner) > 128:
            raise ValueError("Некорректный идентификатор ученика")

    @staticmethod
    def _request_id(request_id):
        if not isinstance(request_id, str) or not 8 <= len(request_id) <= 100:
            raise ValueError("Некорректный request_id")

    def record_session(self, learner: str, session: Session) -> bool:
        """Record a persisted TutorService snapshot after authorization and successful save."""
        self._learner(learner)
        evidence = ExerciseEvidence.from_session(session)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT learner, version FROM assessment_evidence WHERE id=?", (session.id,)).fetchone()
            if existing and existing["learner"] != learner:
                raise Conflict("Занятие уже относится к другому ученику")
            if existing and existing["version"] >= session.version:
                return False
            db.execute("""
                INSERT INTO assessment_evidence VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET version=excluded.version, payload=excluded.payload
            """, (session.id, learner, session.version, _json(asdict(evidence))))
            return True

    def _readiness(self, db, learner):
        rows = db.execute("SELECT payload FROM assessment_evidence WHERE learner=? ORDER BY rowid", (learner,)).fetchall()
        facts = [ExerciseEvidence(**json.loads(row["payload"])) for row in rows]
        result = assess_mastery(facts, self.policy)
        result["evidence_version"] = _fingerprint({
            "policy": asdict(self.policy),
            "facts": [asdict(fact) for fact in facts],
        })
        return result, facts

    def readiness(self, learner: str) -> dict:
        self._learner(learner)
        with closing(self._connect()) as db:
            return self._readiness(db, learner)[0]

    @staticmethod
    def _receipt(db, learner, request_id, fingerprint):
        row = db.execute("SELECT fingerprint, response FROM assessment_receipts WHERE learner=? AND request_id=?",
                         (learner, request_id)).fetchone()
        if row is None:
            return None
        if row["fingerprint"] != fingerprint:
            raise Conflict("request_id уже использован с другими данными")
        return json.loads(row["response"])

    @staticmethod
    def _save_receipt(db, learner, request_id, fingerprint, response):
        db.execute("INSERT INTO assessment_receipts VALUES (?, ?, ?, ?)",
                   (learner, request_id, fingerprint, _json(response)))

    @staticmethod
    def _public(state):
        active = state["status"] == "active"
        returning = state["review_index"] is not None
        items = state["exercises"]
        index = len(state["grades"])
        response = {
            "mode": "learning" if returning else "assessment",
            "assessment_id": state["id"],
            "status": state["status"],
            "version": state["version"],
            "question_count": len(items),
            "question_index": index + 1 if active else None,
            "exercise": Exercise(**items[index]).public() if active else None,
            "allowed_actions": ["submit", "leave"] if active else ["review"] if not returning else [],
        }
        if state["status"] == "completed":
            grades = state["grades"]
            verified = {items[i]["topic"] for i, grade in enumerate(grades) if grade == "verified"}
            weak = sorted({items[i]["topic"] for i, grade in enumerate(grades) if grade != "verified"})
            score = grades.count("verified")
            response["result"] = {
                "score": score, "max_score": len(items), "solved_count": score,
                "reasoning": {
                    "verified": score,
                    "insufficient": grades.count("insufficient_reasoning"),
                    "incorrect": grades.count("incorrect"),
                },
                "demonstrated_topics": sorted(verified - set(weak)), "weak_topics": weak,
                "recommendation": (
                    RECOMMENDATIONS.get(weak[0], "Разбери задания, в которых не удалось обосновать вывод.")
                    if weak else "Можно переходить к следующей теме."
                ),
            }
            if not weak and not returning:
                response["allowed_actions"] = ["next_topic"]
            if state.get("generated"):
                response["result"]["submitted_at"] = state.get("submitted_at")
                response["result"]["evidence"] = [
                    {"question_id": item["exercise_id"], "topic_id": item["topic"], "correct": grades[i] == "verified"}
                    for i, item in enumerate(items)
                ]
                response["result"]["reviews"] = [
                    {"exercise": Exercise(**items[i]).public(), "submission": state["submissions"][i], "status": grade}
                    for i, grade in enumerate(grades) if grade != "verified"
                ]
        if state.get("generated"):
            response["topic"] = items[0]["topic"]
            response["format"] = state.get("format", "explained")
            if state.get("subtopic"):
                response["subtopic"] = state["subtopic"]
        if returning:
            response["review_exercise"] = Exercise(**items[state["review_index"]]).public()
        return response

    def start(self, learner: str, *, evidence_version: str, request_id: str) -> dict:
        self._learner(learner)
        self._request_id(request_id)
        if not isinstance(evidence_version, str) or not re.fullmatch(r"[a-f0-9]{64}", evidence_version):
            raise ValueError("Некорректная версия учебных данных")
        fingerprint = _fingerprint(["start", evidence_version])
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            previous = self._receipt(db, learner, request_id, fingerprint)
            if previous is not None:
                return previous
            readiness, facts = self._readiness(db, learner)
            if readiness["evidence_version"] != evidence_version:
                raise Conflict("Учебные данные изменились. Обновите готовность")
            if not readiness["assessment_available"]:
                raise Conflict("К проверочной пока недостаточно учебных данных")
            rows = db.execute("SELECT payload, evidence_version FROM assessment_runs WHERE learner=? AND evidence_version NOT LIKE 'generated:%' ORDER BY rowid DESC",
                              (learner,)).fetchall()
            states = [(json.loads(row["payload"]), row["evidence_version"]) for row in rows]
            state = next((state for state, revision in states if state["status"] == "active" or revision == evidence_version), None)
            if state is None:
                excluded = {fact.task_key for fact in facts}
                excluded.update(task_key(item["task"]) for before, _ in states for item in before["exercises"])
                exercises = generate_exercises(readiness["studied_topics"], excluded, self.question_count)
                state = {"id": str(uuid4()), "status": "active", "version": 0,
                         "exercises": [asdict(item) for item in exercises], "grades": [], "review_index": None}
                db.execute("INSERT INTO assessment_runs VALUES (?, ?, ?, ?, ?)",
                           (state["id"], learner, evidence_version, 0, _json(state)))
            response = self._public(state)
            self._save_receipt(db, learner, request_id, fingerprint, response)
            return response

    def start_generated(self, learner: str, *, topic: str, difficulty: int, request_id: str, study_context=None,
                        format="explained") -> dict:
        self._learner(learner)
        self._request_id(request_id)
        validate_selection(topic, difficulty)
        if not isinstance(format, str) or format not in ASSESSMENT_FORMATS:
            raise ValueError("Выберите формат проверочной")
        arguments = ["start_generated", topic, difficulty if study_context is None else None]
        if format != "explained":
            arguments.append(format)
        fingerprint = _fingerprint(arguments)
        with self._locks[hash(learner) % len(self._locks)]:
            with closing(self._connect()) as db:
                previous = self._receipt(db, learner, request_id, fingerprint)
                if previous is not None:
                    return previous
                recent = db.execute("""SELECT payload FROM assessment_runs WHERE learner=?
                    AND evidence_version LIKE 'generated:%' ORDER BY rowid DESC LIMIT 5""", (learner,)).fetchall()
            states = [json.loads(row["payload"]) for row in recent]
            active = next((state for state in states if state["status"] == "active"), None)
            if active is None:
                excluded = [item["task"].splitlines()[-1] for state in states[:2] for item in state["exercises"]]
                excluded.extend(task.splitlines()[-1] for task in (study_context or {}).get("recent_tasks", []) if task)
                exercises = generate_course_exercises(self.client, topic, difficulty, self.question_count, excluded,
                                                      study_context=study_context, format=format)
                candidate = {"id": str(uuid4()), "status": "active", "version": 0, "generated": True,
                             "exercises": [asdict(item) for item in exercises], "submissions": [], "grades": [],
                             "review_index": None, "format": format, "subtopic": (study_context or {}).get("subtopic")}
            else:
                candidate = active
            with closing(self._connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                previous = self._receipt(db, learner, request_id, fingerprint)
                if previous is not None:
                    return previous
                # Another process may have opened a control while the model was answering.
                rows = db.execute("""SELECT payload FROM assessment_runs WHERE learner=?
                    AND evidence_version LIKE 'generated:%' ORDER BY rowid DESC LIMIT 1""", (learner,)).fetchall()
                latest = json.loads(rows[0]["payload"]) if rows else None
                if latest and latest["status"] == "active":
                    candidate = latest
                elif active is not None:
                    raise Conflict("Проверочная уже завершена. Начните новую попытку.")
                else:
                    db.execute("INSERT INTO assessment_runs VALUES (?, ?, ?, ?, ?)",
                               (candidate["id"], learner, "generated:" + request_id, 0, _json(candidate)))
                if candidate.get("format", "explained") != format:
                    raise Conflict("В теме уже есть незавершённая проверочная другого формата")
                response = self._public(candidate)
                self._save_receipt(db, learner, request_id, fingerprint, response)
                return response

    @staticmethod
    def _load(db, learner, assessment_id):
        row = db.execute("SELECT payload FROM assessment_runs WHERE id=? AND learner=?",
                         (assessment_id, learner)).fetchone()
        if row is None:
            raise NotFound("Проверочная не найдена")
        return json.loads(row["payload"])

    def get(self, learner: str, assessment_id: str) -> dict:
        self._learner(learner)
        with closing(self._connect()) as db:
            return self._public(self._load(db, learner, assessment_id))

    def generated_history(self, learner: str) -> list[dict]:
        with closing(self._connect()) as db:
            rows = db.execute("""SELECT payload FROM assessment_runs WHERE learner=?
                AND evidence_version LIKE 'generated:%' ORDER BY rowid DESC""", (learner,)).fetchall()
        return [self._public(json.loads(row["payload"])) for row in rows]

    def active_generated(self, learner: str) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute("""SELECT payload FROM assessment_runs WHERE learner=?
                AND evidence_version LIKE 'generated:%' AND json_extract(payload, '$.status')='active'
                ORDER BY rowid DESC LIMIT 1""", (learner,)).fetchone()
        return self._public(json.loads(row["payload"])) if row else None

    def _advance(self, learner, assessment_id, request_id, expected_version, fingerprint, transition):
        self._learner(learner)
        self._request_id(request_id)
        if type(expected_version) is not int or expected_version < 0:
            raise ValueError("Некорректная версия проверочной")
        with self._locks[hash(assessment_id) % len(self._locks)]:
            with closing(self._connect()) as db:
                previous = self._receipt(db, learner, request_id, fingerprint)
                if previous is not None:
                    return previous
                state = self._load(db, learner, assessment_id)
            if state["version"] != expected_version:
                raise Conflict("Версия проверочной устарела")
            notice = transition(state)
            if notice is None:
                state["version"] += 1
            response = self._public(state)
            if notice is not None:
                response["notice"] = notice
            with closing(self._connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                previous = self._receipt(db, learner, request_id, fingerprint)
                if previous is not None:
                    return previous
                if notice is None:
                    changed = db.execute("""
                        UPDATE assessment_runs SET version=?, payload=?
                        WHERE id=? AND learner=? AND version=?
                    """, (state["version"], _json(state), assessment_id, learner, expected_version)).rowcount
                    if not changed:
                        raise Conflict("Проверочная изменилась. Обновите состояние")
                elif self._load(db, learner, assessment_id)["version"] != expected_version:
                    raise Conflict("Проверочная изменилась. Обновите состояние")
                self._save_receipt(db, learner, request_id, fingerprint, response)
            return response

    def submit(self, learner: str, assessment_id: str, *, exercise_id: str, text: str,
               request_id: str, expected_version: int, hint: bool = False) -> dict:
        if not isinstance(text, str) or not text.strip() or len(text) > 4000 or type(hint) is not bool:
            raise ValueError("Некорректная реплика проверочной")
        fingerprint = _fingerprint(["submit", assessment_id, exercise_id, text, hint, expected_version])

        def transition(state):
            if state["status"] != "active":
                raise Conflict("Проверочная уже закончена")
            exercise = Exercise(**state["exercises"][len(state["grades"])])
            if exercise.exercise_id != exercise_id:
                raise Conflict("Обновите текущее задание")
            format = state.get("format", "explained")
            submitted = text
            intent = dialogue_intent(text)
            notice = "Подсказки в проверочной отключены. Можно вернуться к обучению."
            if contains_control(text) or is_extraction_request(text) or is_off_topic(text):
                return notice
            if intent == "clarify":
                instruction = {
                    "choice": "Выбери один из предложенных вариантов.",
                    "short": "Запиши краткий ответ к текущему заданию.",
                    "explained": "Запиши свой ответ и кратко обоснуй ход решения.",
                }[format]
                return f"{instruction} Уточнение не засчитывается как сдача задания."
            utterance = normalized(text)
            if (hint or HELP.search(utterance) or START_HELP.fullmatch(utterance)
                    or asks_for_simplification(text) or intent != "practice"):
                return notice
            if format == "choice":
                if text not in {str(index) for index in range(len(exercise.options))}:
                    raise ValueError("Выберите один из вариантов ответа")
                submitted = exercise.options[int(text)]
                grade = "verified" if submitted == exercise.answer else "incorrect"
            else:
                grade = grade_submission(self.client, exercise, text, format=format)
                if grade == "not_submission":
                    return notice
                if grade == "unconfirmed":
                    return "Проверка ответа не завершилась. Можно повторить отправку."
            state["grades"].append(grade)
            if state.get("generated"):
                state["submissions"].append(submitted)
            if len(state["grades"]) == len(state["exercises"]):
                state["status"] = "completed"
                if state.get("generated"):
                    state["submitted_at"] = now()
            return None

        return self._advance(learner, assessment_id, request_id, expected_version, fingerprint, transition)

    def return_to_learning(self, learner: str, assessment_id: str, *,
                           request_id: str, expected_version: int) -> dict:
        fingerprint = _fingerprint(["return_to_learning", assessment_id, expected_version])

        def transition(state):
            if state["review_index"] is not None:
                raise Conflict("Возврат к обучению уже зафиксирован")
            if state["status"] == "active":
                state["review_index"] = len(state["grades"])
                state["status"] = "abandoned"
            else:
                index = next((i for i, grade in enumerate(state["grades"]) if grade != "verified"), None)
                if index is None:
                    return "Все задания подтверждены. Выберите новую тему."
                state["review_index"] = index
            return None

        return self._advance(learner, assessment_id, request_id, expected_version, fingerprint, transition)
