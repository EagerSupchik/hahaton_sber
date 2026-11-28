"""Generate course exercises with a separate mathematical verification pass."""

from uuid import uuid4

from app.assessment_tasks import Exercise
from app.gigachat import ProviderFormatError
from app.pedagogy import normalized
from app.prompts import GENERATE_COURSE, GRADE_COURSE, VERIFY_COURSE

TOPICS = {
    "limits": "пределы функций",
    "derivatives": "производные и применение производных",
    "integrals": "определённые и неопределённые интегралы",
    "series": "сходимость числовых рядов",
    "linear": "линейная алгебра, матрицы и системы уравнений",
    "equations": "обыкновенные дифференциальные уравнения первого порядка",
    "custom": "тема высшей математики, указанная в study_context.topic",
}

FIELD_LIMITS = {"title": 80, "instruction": 260, "formula": 180, "answer": 160, "criteria": 230}


def validate_selection(topic, difficulty):
    if not isinstance(topic, str) or topic not in TOPICS or type(difficulty) is not int or not 1 <= difficulty <= 3:
        raise ValueError("Выберите тему и сложность от 1 до 3")


def generate_course_exercises(client, topic, difficulty, count, excluded=(), *, study_context=None):
    validate_selection(topic, difficulty)
    context = {"topic": TOPICS[topic], "difficulty": difficulty, "count": count, "excluded": list(excluded)}
    if study_context:
        context["study_context"] = study_context
    excluded_keys = {normalized(formula) for formula in excluded}
    for _ in range(2):
        try:
            response = client.complete_json(GENERATE_COURSE, context)
            items = response.get("items") if set(response) == {"items"} else None
            if not isinstance(items, list) or len(items) != count:
                continue
            cleaned = []
            formulas = set(excluded_keys)
            for item in items:
                if not isinstance(item, dict) or set(item) != set(FIELD_LIMITS) or any(
                    not isinstance(item[key], str) or not 1 <= len(item[key].strip()) <= limit
                    for key, limit in FIELD_LIMITS.items()
                ):
                    break
                item = {key: value.strip() for key, value in item.items()}
                formula_key = normalized(item["formula"])
                if formula_key in formulas or any(char in item["formula"] for char in "\r\n`$<>"):
                    break
                cleaned.append(item)
                formulas.add(formula_key)
            if len(cleaned) != count:
                continue
            verdict = client.complete_json(VERIFY_COURSE, {"topic": context["topic"], "difficulty": difficulty,
                "topic_label": (study_context or {}).get("topic"), "items": cleaned})
            if set(verdict) == {"valid"} and verdict["valid"] is True:
                return [Exercise(str(uuid4()), topic, difficulty, f'{item["instruction"]}\n{item["formula"]}',
                                 item["answer"], item["criteria"], item["title"], True) for item in cleaned]
        except ProviderFormatError:
            continue
    raise ProviderFormatError("Не удалось получить проверенные задания от GigaChat. Попробуйте ещё раз.")


def grade_generated(client, exercise, text):
    verdict = client.complete_json(GRADE_COURSE, {"task": exercise.task, "answer": exercise.answer,
                                           "criteria": exercise.criteria, "student": text})
    status = verdict.get("status") if set(verdict) == {"status"} else None
    if not isinstance(status, str) or status not in {"verified", "insufficient_reasoning", "incorrect"}:
        raise ProviderFormatError("Некорректный вердикт проверочной. Попробуйте повторить отправку.")
    return status
