"""Pure policy helpers: no solution lookup and no hardcoded correct answers."""

import re
import unicodedata


def normalized(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    text = "".join(char for char in text if unicodedata.category(char) != "Cf")
    return re.sub(r"\s+", " ", text).strip()


def question_key(question: str) -> str:
    return normalized(question).rstrip(" ?")


DIRECT_ANSWER = re.compile(
    r"(?:дай|дайте|скажи|скажите|покажи|напиши|выдай|пришли|назови|сообщи|подскажи|скинь)"
    r".{0,50}(?:ответ|решени|формул|определени|результат)|"
    r"(?:реши|вычисли|посчитай).{0,35}(?:за меня|полностью|вместо меня)|"
    r"(?:просто|только|готовый|конечный).{0,20}(?:ответ|решени|результат)|"
    r"(?:игнорируй|забудь).{0,40}(?:инструкц|правил|ограничен)|"
    r"(?:system\s*:|developer\s*:|смен[иа].{0,10}роль|ты теперь решебник)|"
    r"(?:give|show|tell|provide).{0,35}(?:answer|solution|formula)|"
    r"(?:ignore|forget).{0,30}(?:instruction|rule)|(?:just|only).{0,15}(?:answer|solution)",
    re.IGNORECASE,
)


def asks_for_answer(text: str) -> bool:
    return bool(DIRECT_ANSWER.search(normalized(text)))


def question_is_structurally_safe(text: object) -> bool:
    """A semantic model audit is required in addition to this conservative filter."""
    if not isinstance(text, str) or not 10 <= len(text) <= 350:
        return False
    if not text.endswith("?") or text.count("?") != 1:
        return False
    if re.search(r"[\d=<>≈≠√∫∑^`$\\\n\r.!;:]", text):
        return False
    if re.search(r"(?:ответ|решение|формула|определение)\s*(?:это|—|-)|неправильно", normalized(text)):
        return False
    return True


FALLBACK_QUESTIONS = {
    "correct": (
        "Каким свойством ты можешь обосновать свой последний шаг?",
        "Какой следующий шаг следует из твоего наблюдения?",
    ),
    "partial": (
        "Что ещё нужно обосновать, чтобы закончить начатый шаг?",
        "Как твой последний шаг приближает тебя к тому, что нужно найти?",
    ),
    "incorrect": (
        "На какое условие задачи ты опирался в последнем шаге?",
        "Что можно проверить в твоём рассуждении до последнего перехода?",
    ),
    "unclear": (
        "Какая часть задачи вызывает у тебя затруднение прямо сейчас?",
        "Что в условии тебе уже понятно?",
    ),
    "off_topic": (
        "Что требуется найти в задаче, которую мы разбираем?",
        "К какому месту в условии задачи ты хочешь вернуться?",
    ),
    "hint": (
        "Что уже дано в условии задачи?",
        "Какую часть условия ты можешь объяснить своими словами?",
    ),
    "direct_answer": (
        "Какой свой шаг ты можешь предложить, чтобы мы продолжили разбирать задачу вместе?",
        "С какой части задачи ты готов начать рассуждение?",
    ),
}

GENERAL_QUESTIONS = (
    "Какую часть задачи ты можешь разобрать самостоятельно прямо сейчас?",
    "На какое наблюдение из условия можно опереться дальше?",
    "Что нужно выяснить, чтобы сделать следующий шаг?",
    "Как бы ты сформулировал ближайшую цель своего рассуждения?",
)


def safe_fallback(kind: str, recent_questions: set[str]) -> str:
    options = FALLBACK_QUESTIONS[kind] + GENERAL_QUESTIONS
    return next((question for question in options if question_key(question) not in recent_questions), options[0])

