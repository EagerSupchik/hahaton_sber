"""Persistent, interface-independent orchestration of a topic trajectory."""

import hashlib
import json
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from app.dialogue_security import contains_control, is_extraction_request, is_off_topic
from app.mastery import task_key
from app.pedagogy import normalized
from app.store import Conflict, NotFound
from app.topic_catalog import TOPICS, catalog
from app.topic_intent import identify_intent


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _digest(value):
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


class TopicService:
    """Use from an adapter that has already authenticated and scoped the learner."""

    def __init__(self, db_path: str, tutor, assessments: dict | None = None):
        self.db_path = db_path
        self.tutor = tutor
        self.assessments = assessments or {}
        self._locks = [threading.Lock() for _ in range(32)]
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS topic_trajectories (
                    id TEXT PRIMARY KEY, learner TEXT NOT NULL, version INTEGER NOT NULL, state TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS topic_trajectories_learner ON topic_trajectories(learner);
                CREATE TABLE IF NOT EXISTS topic_receipts (
                    learner TEXT NOT NULL, request_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
                    response TEXT NOT NULL, PRIMARY KEY(learner, request_id)
                );
            """)

    def _connect(self):
        return sqlite3.connect(self.db_path, timeout=10)

    @staticmethod
    def _validate(learner, request_id):
        if not isinstance(learner, str) or not learner.strip() or len(learner) > 128:
            raise ValueError("Некорректный идентификатор ученика")
        if not isinstance(request_id, str) or not 8 <= len(request_id) <= 100:
            raise ValueError("Некорректный request_id")

    @staticmethod
    def _receipt(db, learner, request_id, fingerprint):
        row = db.execute("SELECT fingerprint,response FROM topic_receipts WHERE learner=? AND request_id=?",
                         (learner, request_id)).fetchone()
        if not row:
            return None
        if row[0] != fingerprint:
            raise Conflict("request_id уже использован с другими данными")
        return json.loads(row[1])

    @staticmethod
    def _load(db, learner, trajectory_id):
        row = db.execute("SELECT state FROM topic_trajectories WHERE learner=? AND id=?",
                         (learner, trajectory_id)).fetchone()
        if row is None:
            raise NotFound("Учебная траектория не найдена")
        return json.loads(row[0])

    def _write_receipt(self, db, learner, request_id, fingerprint, response):
        db.execute("INSERT INTO topic_receipts VALUES (?,?,?,?)", (learner, request_id, fingerprint, _json(response)))

    @staticmethod
    def _checkpoints(state):
        topic = TOPICS[state["topic_id"]]
        focused = dict(topic.focused).get(state["preferred"])
        return (*topic.checkpoints, focused) if focused else topic.checkpoints

    def _public(self, state):
        topic = TOPICS[state["topic_id"]]
        done_topics = sorted(set(state.get("established", [])) |
                             {item["topic"] for item in state["completed"] if item["hint_count"] == 0})
        status = state["status"]
        response = {
            "trajectory_id": state["id"], "version": state["version"], "status": status,
            "intent": state["intent"], "topic": {"id": topic.id, "title": topic.title},
            "plan": [{"id": key, "title": dict(topic.subtopics)[key]} for key in state["subtopics"]],
            "progress": {
                "diagnostic_observations": sum(state["diagnosis"].values()),
                "diagnostic_answered": len(state["diagnosis"]),
                "level": state["level"],
                "exercises_completed": len(state["completed"]),
                "confirmed_subtopic_ids": done_topics,
            },
            "assessment_available": state["assessment_available"],
        }
        if status == "diagnosis":
            checkpoints = self._checkpoints(state)
            i = len(state["diagnosis"])
            response["diagnostic"] = {"checkpoint_id": checkpoints[i].id, "index": i + 1,
                                      "count": len(checkpoints), "question": checkpoints[i].question}
            response["allowed_actions"] = ["answer_diagnostic"]
        elif status in {"exercise", "between_exercises"}:
            exercise = state["exercise"]
            response["exercise"] = exercise
            response["allowed_actions"] = ["reply", "hint"] if status == "exercise" else ["next_exercise"]
            if status == "between_exercises" and state["assessment_available"]:
                response["allowed_actions"].append("start_assessment")
        elif state["assessment"] is not None:
            response["assessment"] = state["assessment"]
            response["allowed_actions"] = (
                state["assessment"]["allowed_actions"] if status == "assessment"
                else ["next_exercise"] if status == "assessment_result" else []
            )
        return response

    def start(self, learner: str, *, opening_text: str, request_id: str, lecture_text: str | None = None) -> dict:
        self._validate(learner, request_id)
        # Validate sizes before building a fingerprint or issuing a storage transaction.
        identify_intent(opening_text, lecture_text=lecture_text)
        fingerprint = _digest(["start", opening_text, lecture_text])
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            previous = self._receipt(db, learner, request_id, fingerprint)
            if previous is not None:
                return previous
            prior_rows = db.execute("SELECT state FROM topic_trajectories WHERE learner=? ORDER BY rowid DESC",
                                    (learner,)).fetchall()
            prior_states = [json.loads(row[0]) for row in prior_rows]
            prior = prior_states[0] if prior_states else None
            intent = identify_intent(opening_text, previous_topic=prior["topic_id"] if prior else None,
                                     lecture_text=lecture_text)
            topic = TOPICS.get(intent.topic_id)
            if intent.kind == "solve_task" and intent.task:
                result = {"status": "exercise_request", "intent": intent.kind, "task": intent.task}
            elif intent.kind == "solve_task":
                result = {"status": "needs_task", "intent": intent.kind, "question": "Какое условие задачи ты хочешь разобрать?"}
            elif intent.kind == "out_of_domain":
                result = {"status": "out_of_domain", "intent": intent.kind, "suggested_topics": catalog()}
            elif intent.needs_attachment:
                result = {"status": "needs_attachment", "intent": intent.kind,
                          "question": "Пришлёшь текст лекции или фрагмент, который хочешь разобрать?"}
            elif topic is None:
                result = {"status": "needs_topic", "intent": intent.kind, "suggested_topics": catalog(),
                          "question": "Какую тему хочешь изучить или повторить, например пределы?"}
            elif topic.generator is None:
                result = {"status": "unsupported_topic", "intent": intent.kind,
                          "topic": {"id": topic.id, "title": topic.title}, "suggested_topics": catalog()}
            else:
                previous_progress = next((old for old in prior_states if old["topic_id"] == topic.id), None)
                preferred = intent.subtopic_id
                items = [key for key, _ in topic.subtopics]
                established = set()
                if previous_progress:
                    established.update(previous_progress.get("established", []))
                    established.update(item["topic"] for item in previous_progress["completed"] if item["hint_count"] == 0)
                    if not preferred and intent.kind in {"review", "test_prep"}:
                        result = (previous_progress.get("assessment") or {}).get("result", {})
                        preferred = next(iter(result.get("weak_topics", [])), None)
                if preferred not in items:
                    preferred = None
                if preferred:
                    items.remove(preferred)
                    items.insert(0, preferred)
                if preferred == "trigonometric" and "замечательн" in normalized(opening_text) and "remarkable" in items:
                    items.remove("remarkable")
                    items.insert(1, "remarkable")
                state = {
                    "id": str(uuid4()), "version": 0, "status": "diagnosis", "topic_id": topic.id,
                    "intent": intent.kind, "preferred": preferred, "subtopics": items, "level": 1,
                    "diagnosis": {}, "completed": [], "exercise": None, "assessment": None,
                    "established": sorted(established),
                    "assessment_available": False, "used": list(previous_progress["used"]) if previous_progress else [],
                    "tutor_version": 0,
                }
                db.execute("INSERT INTO topic_trajectories VALUES (?,?,?,?)",
                           (state["id"], learner, 0, _json(state)))
                result = self._public(state)
            self._write_receipt(db, learner, request_id, fingerprint, result)
            return result

    def get(self, learner: str, trajectory_id: str) -> dict:
        with closing(self._connect()) as db:
            return self._public(self._load(db, learner, trajectory_id))

    def _transition(self, learner, trajectory_id, request_id, version, operation, arguments, update):
        self._validate(learner, request_id)
        if type(version) is not int or version < 0:
            raise ValueError("Некорректная версия траектории")
        signature = _digest([trajectory_id, version, operation, arguments])
        with self._locks[hash(trajectory_id) % len(self._locks)]:
            with closing(self._connect()) as db:
                replay = self._receipt(db, learner, request_id, signature)
                if replay is not None:
                    return replay
                state = self._load(db, learner, trajectory_id)
            if state["version"] != version:
                raise Conflict("Версия траектории устарела")
            changed = update(state) is not False
            if changed:
                state["version"] += 1
            response = self._public(state)
            with closing(self._connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                replay = self._receipt(db, learner, request_id, signature)
                if replay is not None:
                    return replay
                if changed and not db.execute("UPDATE topic_trajectories SET state=?,version=? WHERE id=? AND learner=? AND version=?",
                                              (_json(state), state["version"], trajectory_id, learner, version)).rowcount:
                    raise Conflict("Траектория изменилась. Обновите состояние")
                if not changed and self._load(db, learner, trajectory_id)["version"] != version:
                    raise Conflict("Траектория изменилась. Обновите состояние")
                self._write_receipt(db, learner, request_id, signature, response)
            return response

    @staticmethod
    def _issue(state, subtopic, difficulty):
        exercise = TOPICS[state["topic_id"]].generator(subtopic, difficulty, set(state["used"]))
        state["used"].append(task_key(exercise.task))
        state.update(
            status="exercise", tutor_version=0,
            exercise={**exercise.public(), "subtopic_id": exercise.topic, "first_question": None, "messages": []},
        )

    def answer_diagnostic(self, learner, trajectory_id, *, text, request_id, expected_version):
        self._validate_text(text)

        def update(state):
            if state["status"] != "diagnosis":
                raise Conflict("Диагностика уже закончена")
            if contains_control(text) or is_extraction_request(text) or is_off_topic(text):
                return False
            checkpoints = self._checkpoints(state)
            checkpoint = checkpoints[len(state["diagnosis"])]
            state["diagnosis"][checkpoint.id] = checkpoint.observes(text)
            if len(state["diagnosis"]) == len(checkpoints):
                known = sum(state["diagnosis"].values())
                state["level"] = 1 if known < len(checkpoints) else 3 if state["intent"] == "deepening" else 2
                self._issue(state, state["subtopics"][0], state["level"])

        return self._transition(learner, trajectory_id, request_id, expected_version, "diagnostic", text, update)

    @staticmethod
    def _validate_text(text):
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 4000:
            raise ValueError("Введите реплику от 1 до 4000 символов")

    def _ensure_tutor_session(self, exercise):
        try:
            saved = self.tutor.store.get(exercise["exercise_id"])
        except NotFound:
            try:
                self.tutor.create(task=exercise["task"], _session_id=exercise["exercise_id"],
                                  difficulty=exercise["difficulty"])
            except sqlite3.IntegrityError:
                pass
            saved = self.tutor.store.get(exercise["exercise_id"])
        if saved.task != exercise["task"]:
            raise Conflict("Упражнение больше не соответствует учебной сессии")

    def reply(self, learner, trajectory_id, *, text, request_id, expected_version, hint=False):
        self._validate_text(text)
        if type(hint) is not bool:
            raise ValueError("Некорректный признак подсказки")

        def update(state):
            if state["status"] != "exercise":
                raise Conflict("Нет активного упражнения")
            exercise = state["exercise"]
            self._ensure_tutor_session(exercise)
            result = self.tutor.reply(exercise["exercise_id"], text=text, hint=hint,
                                      request_id=request_id, expected_version=state["tutor_version"])
            snapshot = self.tutor.store.get(exercise["exercise_id"])
            assessor = self.assessments.get(state["topic_id"])
            if assessor:
                assessor.record_session(learner, snapshot)
                state["assessment_available"] = assessor.readiness(learner)["assessment_available"]
            state["tutor_version"] = result["version"]
            exercise["messages"] = result["messages"]
            if exercise["first_question"] is None:
                exercise["first_question"] = next((message["content"] for message in result["messages"]
                                                   if message["role"] == "assistant"), None)
            if result["status"] == "completed":
                state["completed"].append({"id": exercise["exercise_id"], "topic": exercise["subtopic_id"],
                                           "hint_count": snapshot.hint_count, "difficulty": exercise["difficulty"]})
                state["status"] = "between_exercises"

        return self._transition(learner, trajectory_id, request_id, expected_version, "exercise", [text, hint], update)

    def next_exercise(self, learner, trajectory_id, *, request_id, expected_version):
        def update(state):
            if state["status"] not in {"between_exercises", "assessment_result"}:
                raise Conflict("Сначала заверши текущий этап")
            if state["status"] == "assessment_result":
                result = state["assessment"].get("result", {})
                weak = result.get("weak_topics", [])
                key = weak[0] if weak else state["subtopics"][0]
                self._issue(state, key, 1 if weak else state["level"])
                return
            last = state["completed"][-1]
            topic = last["topic"]
            distinct = [item for item in state["completed"] if item["topic"] == topic]
            if last["hint_count"] != 0:
                self._issue(state, topic, max(1, last["difficulty"] - 1))
            elif len(distinct) < 2:
                self._issue(state, topic, min(3, last["difficulty"] + 1))
            else:
                done = set(state.get("established", [])) | {
                    item["topic"] for item in state["completed"] if item["hint_count"] == 0
                }
                next_topic = next((key for key in state["subtopics"] if key not in done), state["subtopics"][0])
                self._issue(state, next_topic, state["level"])

        return self._transition(learner, trajectory_id, request_id, expected_version, "next", None, update)

    def start_assessment(self, learner, trajectory_id, *, request_id, expected_version):
        def update(state):
            if state["status"] != "between_exercises" or not state["assessment_available"]:
                raise Conflict("Проверочная пока недоступна")
            assessor = self.assessments[state["topic_id"]]
            revision = assessor.readiness(learner)["evidence_version"]
            state["assessment"] = assessor.start(learner, evidence_version=revision, request_id=request_id)
            state["status"] = "assessment" if state["assessment"]["status"] == "active" else "assessment_result"

        return self._transition(learner, trajectory_id, request_id, expected_version, "start_assessment", None, update)

    def assessment_reply(self, learner, trajectory_id, *, exercise_id, text, request_id, expected_version):
        self._validate_text(text)

        def update(state):
            if state["status"] != "assessment":
                raise Conflict("Нет активной проверочной")
            before = state["assessment"]
            assessor = self.assessments[state["topic_id"]]
            result = assessor.submit(learner, before["assessment_id"], exercise_id=exercise_id,
                                     text=text, request_id=request_id, expected_version=before["version"])
            state["assessment"] = result
            if "notice" in result:
                return False
            if result["status"] == "completed":
                done = set(state.get("established", [])) | {
                    item["topic"] for item in state["completed"] if item["hint_count"] == 0
                }
                passed = result["result"]["score"] == result["result"]["max_score"]
                state["status"] = "topic_completed" if passed and done >= set(state["subtopics"]) else "assessment_result"

        return self._transition(learner, trajectory_id, request_id, expected_version, "assessment_reply",
                                [exercise_id, text], update)

    def leave_assessment(self, learner, trajectory_id, *, request_id, expected_version):
        def update(state):
            if state["status"] != "assessment":
                raise Conflict("Нет активной проверочной")
            snapshot = state["assessment"]
            assessor = self.assessments[state["topic_id"]]
            state["assessment"] = assessor.return_to_learning(learner, snapshot["assessment_id"],
                                                               request_id=request_id, expected_version=snapshot["version"])
            topic = state["assessment"]["review_exercise"]["topic"]
            self._issue(state, topic, 1)

        return self._transition(learner, trajectory_id, request_id, expected_version, "leave_assessment", None, update)
