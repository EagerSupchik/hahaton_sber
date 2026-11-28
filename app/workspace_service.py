"""Owner-scoped orchestration shared by the authenticated HTTP routes."""

import re
from datetime import datetime, timedelta, timezone

from app.generated_content import ASSESSMENT_FORMATS, TOPICS, generate_course_exercises
from app.mastery import ExerciseEvidence, MasteryPolicy, assess_mastery
from app.pedagogy import normalized
from app.scaffolding import asks_for_simplification
from app.store import Conflict, NotFound
from app.topic_intent import TOPIC_ALIASES, identify_intent
from app.workspace import clean, topic_key

SWITCH = re.compile(r"^(?:давай\s+)?(?:(?:(?:я\s+)?хочу|можно)\s+)?(?:"
                    r"(?:смен\w*|поменя\w*|переключ\w*)\s+(?:подтему|тему|задачу)(?:\s+(?:на|к|по))?"
                    r"|перей(?:дем|ти|д[её]м)\s+(?:к|на)"
                    r"|(?:теперь\s+)?(?:пореша(?:ем|ть)|потрениру(?:емся|юсь)|попрактику(?:емся|юсь)|разберем|разобрать|повторим|повторить)"
                    r"|(?:а\s+)?теперь\s+хочу(?:\s+(?:решать|разобрать|повторить))?)(?:[\s:,.—-]+(.*))?$")
CASUAL_SWITCH = re.compile(r"^давай\s+теперь\s+(.+)$")
NEXT = re.compile(r"^(?:давай\s+)?(?:следующ\w+|нов(?:ую|ая)|друг(?:ую|ая))\s+задач\w*[.!?]*$")
TOPIC_CHECK_POLICY = MasteryPolicy(minimum_exercises=2, minimum_unassisted=1, minimum_topics=1)
TOPIC_NAMES = {"limits": "Пределы", "derivatives": "Производные", "integrals": "Интегралы", "series": "Ряды",
               "linear": "Линейная алгебра", "equations": "Дифференциальные уравнения", "geometry": "Геометрия"}
COURSE_ALIASES = {key: value for key, value in TOPIC_ALIASES.items() if key != "differential_equations"} | {
    "equations": TOPIC_ALIASES["differential_equations"],
    "series": r"\b(?:ряд(?:ы|ов|ам|ах|ом|е)?|степенн\w+\s+ряд\w*)\b",
    "linear": r"\b(?:линейн\w+\s+алгебр\w*|матриц\w*|определител\w*|слау)\b",
    "geometry": r"\b(?:геометри\w*|пифагор\w*|треугольник\w*)\b",
}
STUDY_REQUEST = re.compile(r"^(?:(?:(?:ты\s+)?можешь|можно|пожалуйста|привет|а|я\s+хочу|хочу)\s*,?\s+)*"
                           r"(?:поясн\w*|объясн\w*|расскаж\w*|рассказ\w*|разбер\w*|разобра\w*|"
                           r"вычисли\w*|найд\w*|реши\w*|изуч\w*|что\s+(?:такое|значит)|как\s+(?:найти|вычислить|решать))\b")
WORK_NOUN = r"(?:контрольн\w*(?:\s+работ\w*)?|проверочн\w*(?:\s+работ\w*)?|кр|тест)"
WORK_VERB = r"(?:созда\w*|сдела\w*|сгенерир\w*|состав\w*|подготов(?:ь|ьте|ить|ишь|ите)|дай|дайте|выдай|открой)"
WORK_REQUEST = re.compile(rf"\b{WORK_VERB}\b.{{0,45}}\b{WORK_NOUN}\b|\b(?:хочу|можно|давай|нужн\w*)\s+(?:пройти\s+)?{WORK_NOUN}\b"
                          rf"|\b{WORK_NOUN}\b.{{0,36}}\b{WORK_VERB}\b")
WORK_NEGATION = re.compile(rf"\bне\s+(?:надо\s+|нужно\s+)?(?:{WORK_VERB}|хочу|нужн\w*)\b")


def _course_topics(text):
    return {topic for topic, pattern in COURSE_ALIASES.items() if re.search(pattern, normalized(text))}


def _require_fields(data, required, optional=()):
    required = set(required)
    if not required <= data.keys() or data.keys() - required - set(optional):
        raise ValueError("Проверьте поля запроса")


def _learner(folder):
    return f'account:{folder["account_id"]}:{folder["id"]}'


def _initial_stats(topic):
    return {"topic": topic, "chats": 0, "solved": 0, "assessments": 0, "correct": 0, "answered": 0}


def _difficulty(stats):
    if stats["answered"] >= 3:
        rate = stats["correct"] / stats["answered"]
        return 3 if rate >= .8 else 2 if rate >= .55 else 1
    return min(3, 1 + stats["solved"] // 2)


def _subtopic_key(text):
    if re.search(r"(?:∞|бесконечн|infty)", text, re.I):
        return "infinity"
    return identify_intent(text).subtopic_id or normalized(text)


def _exercises(sessions):
    exercises = []
    for session in sessions:
        exercises.extend(exercise for exercise in session.previous_exercises if exercise["task"])
        if session.task:
            note = ExerciseEvidence.from_session(session)
            exercises.append({"task": session.task, "subtopic": session.subtopic, "difficulty": session.difficulty,
                              "evidence": vars(note), "messages": [vars(message) for message in session.messages],
                              "mistakes": session.mistakes[-4:]})
    return sorted(exercises, key=lambda item: item["evidence"]["occurred_at"], reverse=True)


def _mastery(exercises):
    facts = [ExerciseEvidence(**item["evidence"]) for item in exercises]
    distinct, independent = set(), set()
    for item, fact in zip(exercises, facts):
        if fact.verified:
            key = fact.task_key or normalized(item["task"])
            distinct.add(key)
            if fact.hint_count == 0:
                independent.add(key)
    result = assess_mastery(facts, TOPIC_CHECK_POLICY)
    supported = len({fact.task_key for fact in facts if fact.verified and fact.topic != "unclassified" and fact.task_key}) >= 2
    ready = result["assessment_available"] if supported else len(distinct) >= 2 and bool(independent)
    return {"confirmed_exercises": len(distinct), "independent_exercises": len(independent),
            "readiness": ready, "weak_skills": result["weak_topics"]}


class WorkspaceService:
    def __init__(self, repository, tutor, assessments):
        self.repository = repository
        self.tutor = tutor
        self.assessments = assessments

    def stats(self, account_id):
        by_topic = {item["topic"]: {**_initial_stats(item["topic"]), **item} for item in self.repository.topic_stats(account_id)}
        representative = {}
        for listed in self.repository.folders(account_id):
            if listed["free"]:
                continue
            folder = {**listed, "account_id": account_id}
            topic = topic_key(folder)
            representative[topic] = folder
            totals = by_topic.setdefault(topic, _initial_stats(topic))
            for control in self.assessments.generated_history(_learner(folder)):
                if control["status"] == "completed":
                    totals["assessments"] += 1
                    totals["correct"] += control["result"]["score"]
                    totals["answered"] += control["result"]["max_score"]
        return [{**item, "difficulty": self.context(representative[topic])["progress"]["difficulty"]
                 if topic in representative else _difficulty(item)} for topic, item in by_topic.items()]

    def context(self, folder, exclude="", *, session=None, subtopic=""):
        if folder["free"]:
            return {}
        sessions = self.repository.practice_sessions(folder, exclude)
        if session is not None:
            sessions.append(session)
        exercises = _exercises(sessions)
        focused = []
        if subtopic:
            key = _subtopic_key(subtopic)
            focused = [item for item in exercises if item["subtopic"] and _subtopic_key(item["subtopic"]) == key]
        history_exercises = [item for item in focused + [item for item in exercises if item not in focused]
                             if any(message["role"] == "user" for message in item["messages"])]
        history = [{"task": item["task"][:450], "subtopic": item["subtopic"],
                    "confirmed": item["evidence"]["verified"], "hint_count": item["evidence"]["hint_count"],
                    "mistakes": [note[:175] for note in item["mistakes"]],
                    "student_notes": [message["content"][:350] for message in item["messages"] if message["role"] == "user"][-2:]}
                   for item in history_exercises[:6]]
        stats = _initial_stats(topic_key(folder))
        stats["chats"] = len(sessions)
        stats["solved"] = len({normalized(item["task"]) for item in (focused or exercises) if item["evidence"]["verified"]})
        outcomes = []
        for related in self.repository.folders(folder["account_id"]):
            if related["free"] or topic_key(related) != topic_key(folder):
                continue
            results = self.assessments.generated_history(_learner({**related, "account_id": folder["account_id"]}))
            outcomes.extend(item for item in results if item["status"] == "completed")
        matching = [work for work in outcomes if subtopic and work.get("subtopic") and _subtopic_key(work["subtopic"]) == key]
        outcomes = sorted(matching or outcomes, key=lambda work: work["result"]["submitted_at"] or "", reverse=True)[:3]
        stats["assessments"] = len(outcomes)
        stats["correct"] = sum(work["result"]["score"] for work in outcomes)
        stats["answered"] = sum(work["result"]["max_score"] for work in outcomes)
        weak_tasks = [review["exercise"]["task"][:350] for work in outcomes for review in work["result"]["reviews"]][:4]
        mastery = _mastery(exercises)
        difficulty = _difficulty(stats)
        recent_attempts = focused or exercises
        latest = next((item for item in recent_attempts if item["evidence"]["verified"] or item["mistakes"]), None)
        if stats["answered"] < 3 and latest and latest["evidence"]["verified"] and latest["evidence"]["hint_count"] == 0:
            profile = _mastery(focused) if focused else mastery
            difficulty = max(difficulty, min(3, 1 + profile["independent_exercises"]))
        elif latest and latest["mistakes"]:
            difficulty = max(1, difficulty - 1)
        return {"topic": folder["topic"], "subtopic": subtopic, "materials": folder.get("material", ""),
                "previous_chats": history, "recent_tasks": [item["task"] for item in exercises[:12]],
                "progress": {**stats, **mastery, "weak_tasks": weak_tasks, "difficulty": difficulty}}

    def _offer(self, folder, chat, session):
        if folder["free"]:
            return None
        explicit = session.assessment_request
        if not explicit and (chat["review_key"] or session.status != "completed" or session.choosing_subtopic):
            return None
        offer_id = explicit["id"] if explicit else session.exercise_number
        decision = self.repository.offer(session.id, offer_id)
        if decision is not None:
            if decision["decision"] == "declined":
                return {"id": offer_id, "status": "declined"}
            return {"id": offer_id, "status": "ready" if decision["work_id"] else "confirmed",
                    "format": decision["decision"], "work_id": decision["work_id"]}
        work = self.assessments.active_generated(_learner(folder))
        if work:
            return {"status": "existing", "work_id": work["assessment_id"]}
        if explicit or self.context(folder, session.id, session=session, subtopic=session.subtopic)["progress"]["readiness"]:
            return {"id": offer_id, "status": "pending"}
        return None

    def _route(self, folder, chat, session, text, change):
        words = normalized(text).strip(".!? «»")
        work = bool(WORK_REQUEST.search(words) and not WORK_NEGATION.search(words))
        subjects = _course_topics(words)
        if folder["free"]:
            if work:
                target = f' «{TOPIC_NAMES[next(iter(subjects))]}»' if len(subjects) == 1 else ""
                return f"Открой или создай чат в учебной теме{target}, чтобы выбрать формат и пройти контрольную."
            return None
        if subjects and (session.choosing_subtopic or change or work or STUDY_REQUEST.match(words)
                         or SWITCH.fullmatch(words) or CASUAL_SWITCH.fullmatch(words)
                         or words in {normalized(name) for name in TOPIC_NAMES.values()}):
            current = {folder["catalog_topic"]}
            if "custom" in current:
                current = _course_topics(folder["topic"])
            if current and not subjects & current:
                names = " или ".join(f"«{TOPIC_NAMES[topic]}»" for topic in sorted(subjects))
                return f"В этом чате мы занимаемся темой «{folder['topic']}». Чтобы разобрать запрос, открой или создай чат по теме {names}."
        if work:
            offer = self._offer(folder, chat, session)
            if not offer or offer["status"] in {"declined", "ready"}:
                # Explicit requests use negative chat versions, distinct from automatic exercise offers.
                session.assessment_request = {"id": -(session.version + 1), "subtopic": session.subtopic}
            return ""
        return None

    def _view_session(self, folder, chat, session, response=None):
        public = response if response is not None else session.public()
        if public["version"] == session.version:
            public["assessment_offer"] = self._offer(folder, chat, session)
        return public

    def get(self, account_id, path):
        parts = path.strip("/").split("/")
        if parts == ["folders"]:
            return self.repository.folders(account_id)
        if parts == ["stats"]:
            return self.stats(account_id)
        if parts == ["dashboard"]:
            today = datetime.now(timezone.utc).date()
            start = today - timedelta(days=today.weekday(), weeks=25)
            activity = {(item["date"], item["id"]): {**item, "works": 0}
                        for item in self.repository.activity(account_id, start.isoformat())}
            for work in self.get(account_id, "assessments"):
                if not work["date"] or work["date"][:10] < start.isoformat():
                    continue
                date = work["date"][:10]
                item = activity.setdefault((date, work["folder_id"]), {"date": date, "id": work["folder_id"],
                    "name": work["folder_name"], "turns": 0, "works": 0})
                item["works"] += 1
            return {"start": start.isoformat(), "today": today.isoformat(), "activity": list(activity.values()),
                    "stats": [row for row in self.stats(account_id) if row["topic"] != "free"]}
        if parts == ["assessments"]:
            history = []
            for folder in self.repository.folders(account_id):
                if folder["free"]:
                    continue
                for work in self.assessments.generated_history(_learner({**folder, "account_id": account_id})):
                    if work["status"] == "completed":
                        result = work["result"]
                        history.append({"id": work["assessment_id"], "folder_id": folder["id"], "folder_name": folder["name"],
                                        "date": result["submitted_at"], "score": result["score"], "total": result["max_score"]})
            return sorted(history, key=lambda item: item["date"] or "", reverse=True)
        if len(parts) == 2 and parts[0] == "folders":
            folder = self.repository.folder(account_id, parts[1])
            return {**folder, "chats": self.repository.chats(folder["id"])}
        if len(parts) == 2 and parts[0] == "chats":
            chat = self.repository.chat(account_id, parts[1])
            folder = self.repository.folder(account_id, chat["folder_id"])
            return {"chat": chat, "session": self._view_session(folder, chat, self.tutor.store.get(parts[1]))}
        if len(parts) in {3, 4} and parts[0] == "folders" and parts[2] == "assessments":
            folder = self._assessment_folder(account_id, parts[1])
            if len(parts) == 3:
                return self.assessments.generated_history(_learner(folder))
            return self.assessments.get(_learner(folder), parts[3])
        raise NotFound("Маршрут не найден")

    def _assessment_folder(self, account_id, folder_id):
        folder = self.repository.folder(account_id, folder_id)
        if folder["free"]:
            raise NotFound("Проверочные доступны в учебных темах")
        return folder

    def create_chat(self, folder, data):
        _require_fields(data, (), ("task", "catalog_topic", "title"))
        task = clean(data.get("task", ""), 4000)
        title = clean(data.get("title", ""), 96)
        topic = data.get("catalog_topic", "") if folder["free"] else folder["catalog_topic"]
        if not isinstance(topic, str) or (topic and topic not in TOPICS):
            raise ValueError("Выберите тему из списка")
        context = self.context(folder)
        difficulty = context["progress"]["difficulty"] if context else 2
        if not task and not folder["free"]:
            meta = {"folder_id": folder["id"], "title": title or "Новый чат", "study_topic": topic_key(folder)}
            return self.tutor.create(workspace=meta, difficulty=difficulty, choose_subtopic=True)
        if not task:
            if not topic or (folder["free"] and topic == "custom"):
                raise ValueError("Выберите тему или введите условие")
            exercise = generate_course_exercises(self.tutor.client, topic, difficulty, 1)[0]
            task, title = exercise.task, exercise.title
        meta = {"folder_id": folder["id"], "title": title or task.splitlines()[0][:76],
                "study_topic": "free" if folder["free"] else topic_key(folder)}
        return self.tutor.create(task=task, difficulty=difficulty, workspace=meta)

    def _practice(self, folder, session, text, change):
        text = clean(text, 4000, 1)
        words = normalized(text).strip(".!? «»")
        switch = SWITCH.fullmatch(words) or CASUAL_SWITCH.fullmatch(words)
        if session.choosing_subtopic and asks_for_simplification(text):
            subtopic = session.subtopic or folder["topic"]
        elif session.choosing_subtopic or not session.task:
            subtopic = switch[1] if switch else text
        elif NEXT.fullmatch(words):
            subtopic = session.subtopic or folder["topic"]
        elif change or switch:
            subtopic = switch[1] if switch else text
        else:
            return None
        if not subtopic or subtopic in {"другая", "другую", "новая", "новую"}:
            return "clarify"
        subtopic = subtopic[:140]
        intent = identify_intent(text, previous_topic=folder["catalog_topic"])
        if intent.kind == "out_of_domain":
            return "clarify"
        context = self.context(folder, session.id, session=session, subtopic=subtopic)
        difficulty = context["progress"]["difficulty"]
        task = intent.task
        if not task:
            excluded = list(dict.fromkeys(item.splitlines()[-1] for item in context["recent_tasks"]))
            task = generate_course_exercises(self.tutor.client, folder["catalog_topic"], difficulty, 1, excluded,
                                             study_context=context)[0].task
        return task, subtopic, difficulty, context

    def _decide(self, folder, chat, data):
        _require_fields(data, ("offer_id", "decision"))
        episode, decision = data["offer_id"], data["decision"]
        if type(episode) is not int or not isinstance(decision, str) or decision not in ASSESSMENT_FORMATS | {"declined"}:
            raise ValueError("Проверьте решение по проверочной")
        session = self.tutor.store.get(chat["session_id"])
        previous = self.repository.offer(session.id, episode)
        if previous is None:
            offer = self._offer(folder, chat, session)
            if not offer or offer["status"] != "pending" or offer["id"] != episode:
                raise Conflict("Предложение изменилось. Обновите чат.")
        saved = previous or self.repository.decide_offer(session.id, episode, decision, session.version)
        if saved["decision"] != decision:
            raise Conflict("Решение по этому предложению уже сохранено")
        if decision != "declined" and not saved["work_id"]:
            subtopic = session.subtopic
            if episode < 0 and session.assessment_request and session.assessment_request["id"] == episode:
                subtopic = session.assessment_request["subtopic"]
            elif 0 <= episode < len(session.previous_exercises):
                subtopic = session.previous_exercises[episode]["subtopic"]
            context = self.context(folder, session.id, session=session, subtopic=subtopic)
            work = self.assessments.start_generated(_learner(folder), topic=folder["catalog_topic"],
                difficulty=context["progress"]["difficulty"], study_context=context, format=decision,
                request_id=f"offer:{session.id}:{episode}")
            self.repository.link_offer(session.id, episode, work["assessment_id"])
        return self._view_session(folder, chat, self.tutor.store.get(session.id))

    def _review(self, folder, work_id, exercise_id):
        work = self.assessments.get(_learner(folder), work_id)
        review = next((item for item in work.get("result", {}).get("reviews", [])
                       if item["exercise"]["exercise_id"] == exercise_id), None)
        if review is None:
            raise NotFound("Разбор задания не найден")
        review_key = f"{work_id}:{exercise_id}"
        existing = self.repository.find_review(review_key)
        if existing:
            return self.tutor.store.get(existing).public()
        meta = {"folder_id": folder["id"], "title": f'Разбор: {review["exercise"]["title"]}',
                "study_topic": topic_key(folder), "review_key": review_key, "review_text": review["submission"]}
        try:
            return self.tutor.create(task=review["exercise"]["task"], workspace=meta)
        except Conflict:
            return self.tutor.store.get(self.repository.find_review(review_key)).public()

    def post(self, account_id, path, data):
        parts = path.strip("/").split("/")
        if parts == ["folders"]:
            _require_fields(data, ("name", "topic", "catalog_topic"), ("material", "parent_id"))
            if not isinstance(data["catalog_topic"], str) or data["catalog_topic"] not in TOPICS:
                raise ValueError("Выберите учебный раздел")
            return 201, self.repository.create_folder(account_id, **data)
        if len(parts) == 3 and parts[0] == "chats" and parts[2] == "messages":
            _require_fields(data, ("text", "request_id", "expected_version"), ("hint", "change_subtopic"))
            chat = self.repository.chat(account_id, parts[1])
            folder = self.repository.folder(account_id, chat["folder_id"])
            before = self.tutor.store.get(parts[1])
            context = self.context(folder, parts[1], session=before if not chat["review_key"] else None, subtopic=before.subtopic)
            if chat["review_text"] is not None:
                context["assessment_submission"] = chat["review_text"][:2500]
            practice = None
            if not folder["free"] and not chat["review_key"]:
                practice = lambda session, text, change: self._practice(folder, session, text, change)
            if data.get("change_subtopic") and practice is None:
                raise ValueError("Смена подтемы доступна в учебной теме")
            result = self.tutor.reply(parts[1], **data, study_context=context, practice=practice,
                                     route=lambda session, text, change: self._route(folder, chat, session, text, change))
            return 200, self._view_session(folder, chat, self.tutor.store.get(parts[1]), result)
        if len(parts) == 3 and parts[0] == "chats" and parts[2] == "assessment-offer":
            chat = self.repository.chat(account_id, parts[1])
            folder = self._assessment_folder(account_id, chat["folder_id"])
            return 200, self._decide(folder, chat, data)
        if len(parts) >= 3 and parts[0] == "folders":
            if parts[2:] == ["chats"]:
                return 201, self.create_chat(self.repository.folder(account_id, parts[1]), data)
            if parts[2] == "assessments":
                folder = self._assessment_folder(account_id, parts[1])
                learner = _learner(folder)
                if len(parts) == 5 and parts[4] == "submissions":
                    _require_fields(data, ("text", "request_id", "expected_version", "exercise_id"))
                    return 200, self.assessments.submit(learner, parts[3], **data)
                if len(parts) == 5 and parts[4] == "review":
                    _require_fields(data, ("exercise_id",))
                    return 201, self._review(folder, parts[3], data["exercise_id"])
        raise NotFound("Маршрут не найден")
