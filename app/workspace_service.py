"""Owner-scoped orchestration shared by the authenticated HTTP routes."""

from app.generated_content import TOPICS, generate_course_exercises
from app.store import Conflict, NotFound
from app.workspace import clean


def _require_fields(data, required, optional=()):
    required = set(required)
    if not required <= data.keys() or data.keys() - required - set(optional):
        raise ValueError("Проверьте поля запроса")


def _learner(folder):
    return f'account:{folder["account_id"]}:{folder["id"]}'


def _topic_key(folder):
    return folder["catalog_topic"] if folder["catalog_topic"] != "custom" else folder["topic"].casefold()


def _initial_stats(topic):
    return {"topic": topic, "chats": 0, "solved": 0, "assessments": 0, "correct": 0, "answered": 0}


def _difficulty(stats):
    if stats["answered"] >= 3:
        rate = stats["correct"] / stats["answered"]
        return 3 if rate >= .8 else 2 if rate >= .55 else 1
    return min(3, 1 + stats["solved"] // 2)


def _previous_formulas(context):
    return list(dict.fromkeys(chat["task"].splitlines()[-1][:180] for chat in context.get("previous_chats", []) if chat["task"]))


class WorkspaceService:
    def __init__(self, repository, tutor, assessments):
        self.repository = repository
        self.tutor = tutor
        self.assessments = assessments

    def stats(self, account_id):
        by_topic = {item["topic"]: {**_initial_stats(item["topic"]), **item} for item in self.repository.topic_stats(account_id)}
        for listed in self.repository.folders(account_id):
            if listed["free"]:
                continue
            folder = {**listed, "account_id": account_id}
            topic = _topic_key(folder)
            totals = by_topic.setdefault(topic, _initial_stats(topic))
            for control in self.assessments.generated_history(_learner(folder)):
                if control["status"] == "completed":
                    totals["assessments"] += 1
                    totals["correct"] += control["result"]["score"]
                    totals["answered"] += control["result"]["max_score"]
        return [{**item, "difficulty": _difficulty(item)} for item in by_topic.values()]

    def context(self, folder, exclude=""):
        context = self.repository.context(folder, exclude)
        if not context:
            return context
        topic = _topic_key(folder)
        stats = next((item for item in self.stats(folder["account_id"]) if item["topic"] == topic), _initial_stats(topic))
        return {**context, "progress": stats}

    def get(self, account_id, path):
        parts = path.strip("/").split("/")
        if parts == ["folders"]:
            return self.repository.folders(account_id)
        if parts == ["stats"]:
            return self.stats(account_id)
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
            return {"chat": chat, "session": self.tutor.store.get(parts[1]).public()}
        if len(parts) in {3, 4} and parts[0] == "folders" and parts[2] == "assessments":
            folder = self._assessment_folder(account_id, parts[1])
            if len(parts) == 3:
                return self.assessments.generated_history(_learner(folder))
            return self.assessments.get(_learner(folder), parts[3])
        raise NotFound("Маршрут не найден")

    def _assessment_folder(self, account_id, folder_id):
        folder = self.repository.folder(account_id, folder_id)
        if folder["free"]:
            raise NotFound("Проверочные доступны в тематических папках")
        return folder

    def create_chat(self, folder, data):
        _require_fields(data, (), ("task", "catalog_topic", "title"))
        task = clean(data.get("task", ""), 4000)
        title = clean(data.get("title", ""), 96)
        context = self.context(folder)
        topic = data.get("catalog_topic", "") if folder["free"] else folder["catalog_topic"]
        if not isinstance(topic, str) or (topic and topic not in TOPICS):
            raise ValueError("Выберите тему из списка")
        difficulty = _difficulty(context["progress"]) if context else 2
        if not task:
            if not topic or (folder["free"] and topic == "custom"):
                raise ValueError("Выберите тему или введите условие")
            exercise = generate_course_exercises(self.tutor.client, topic, difficulty, 1, _previous_formulas(context), study_context=context)[0]
            task, title = exercise.task, exercise.title
        meta = {"folder_id": folder["id"], "title": title or task.splitlines()[0][:76],
                "study_topic": "free" if folder["free"] else _topic_key(folder)}
        return self.tutor.create(task=task, difficulty=difficulty, workspace=meta)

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
                "study_topic": _topic_key(folder), "review_key": review_key, "review_text": review["submission"]}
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
            _require_fields(data, ("text", "request_id", "expected_version"), ("hint",))
            chat = self.repository.chat(account_id, parts[1])
            folder = self.repository.folder(account_id, chat["folder_id"])
            context = self.context(folder, parts[1])
            if chat["review_text"] is not None:
                context["assessment_submission"] = chat["review_text"][:2500]
            return 200, self.tutor.reply(parts[1], **data, study_context=context)
        if len(parts) >= 3 and parts[0] == "folders":
            if parts[2:] == ["chats"]:
                return 201, self.create_chat(self.repository.folder(account_id, parts[1]), data)
            if parts[2] == "assessments":
                folder = self._assessment_folder(account_id, parts[1])
                learner = _learner(folder)
                if len(parts) == 3:
                    _require_fields(data, ("request_id",))
                    context = self.context(folder)
                    return 201, self.assessments.start_generated(learner, topic=folder["catalog_topic"],
                        difficulty=_difficulty(context["progress"]), study_context=context, **data)
                if len(parts) == 5 and parts[4] == "submissions":
                    _require_fields(data, ("text", "request_id", "expected_version", "exercise_id"))
                    return 200, self.assessments.submit(learner, parts[3], **data)
                if len(parts) == 5 and parts[4] == "review":
                    _require_fields(data, ("exercise_id",))
                    return 201, self._review(folder, parts[3], data["exercise_id"])
        raise NotFound("Маршрут не найден")
