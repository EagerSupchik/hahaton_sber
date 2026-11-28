"""Generate course exercises with a separate mathematical verification pass."""

from uuid import uuid4

from app.assessment_tasks import Exercise
from app.dialogue_security import clean_context, contains_control
from app.gigachat import ProviderFormatError
from app.pedagogy import normalized
from app.prompts import GENERATE_CHOICES, GENERATE_COURSE, VERIFY_COURSE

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
ASSESSMENT_FORMATS = {"choice", "short", "explained"}


def validate_selection(topic, difficulty):
    if not isinstance(topic, str) or topic not in TOPICS or type(difficulty) is not int or not 1 <= difficulty <= 3:
        raise ValueError("Выберите тему и сложность от 1 до 3")


def generate_course_exercises(client, topic, difficulty, count, excluded=(), *, study_context=None, format="explained"):
    validate_selection(topic, difficulty)
    context = {"topic": TOPICS[topic], "difficulty": difficulty, "count": count, "excluded": clean_context(list(excluded))}
    if format != "explained":
        context["format"] = format
    study_context = clean_context(study_context)
    if study_context:
        context["study_context"] = study_context
    excluded_keys = {normalized(formula) for formula in excluded}
    fields = set(FIELD_LIMITS)
    if format == "choice":
        fields.add("options")
    for _ in range(2):
        try:
            response = client.complete_json(GENERATE_CHOICES if format == "choice" else GENERATE_COURSE, context)
            items = response.get("items") if set(response) == {"items"} else None
            if not isinstance(items, list) or len(items) != count:
                continue
            cleaned = []
            formulas = set(excluded_keys)
            for item in items:
                if not isinstance(item, dict) or set(item) != fields or any(
                    not isinstance(item[key], str) or not 1 <= len(item[key].strip()) <= limit
                    for key, limit in FIELD_LIMITS.items()
                ):
                    break
                cleaned_item = {key: item[key].strip() for key in FIELD_LIMITS}
                if format == "choice":
                    options = item["options"]
                    if not isinstance(options, list) or len(options) != 4 or any(
                        not isinstance(option, str) or not 1 <= len(option.strip()) <= 160 or "\n" in option
                        for option in options
                    ):
                        break
                    options = [option.strip() for option in options]
                    if len({normalized(option) for option in options}) != 4 or cleaned_item["answer"] not in options:
                        break
                    cleaned_item["options"] = options
                item = cleaned_item
                formula_key = normalized(item["formula"])
                if (formula_key in formulas or any(char in item["formula"] for char in "\r\n`$<>\\")
                        or any(contains_control(value) for value in item.values() if isinstance(value, str))
                        or any(contains_control(option) for option in item.get("options", ()))):
                    break
                cleaned.append(item)
                formulas.add(formula_key)
            if len(cleaned) != count:
                continue
            verdict = client.complete_json(VERIFY_COURSE, {"topic": context["topic"], "difficulty": difficulty,
                "topic_label": (study_context or {}).get("topic"), "subtopic": (study_context or {}).get("subtopic"),
                "items": cleaned})
            if set(verdict) == {"valid"} and verdict["valid"] is True:
                return [Exercise(str(uuid4()), topic, difficulty, f'{item["instruction"]}\n{item["formula"]}',
                                 item["answer"], item["criteria"], item["title"], True,
                                 tuple(item.get("options", ()))) for item in cleaned]
        except ProviderFormatError:
            continue
    raise ProviderFormatError("Не удалось получить проверенные задания от GigaChat. Попробуйте ещё раз.")
