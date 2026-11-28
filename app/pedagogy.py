"""Pure policy helpers: no solution lookup and no hardcoded correct answers."""

import re
import unicodedata


def normalized(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    text = "".join(char for char in text if unicodedata.category(char) != "Cf")
    return re.sub(r"\s+", " ", text).strip()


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


def safe_fallback(hint: bool = False) -> str:
    if hint:
        return "Какую самую простую часть условия ты можешь объяснить своими словами?"
    return "Как ты можешь проверить свой последний шаг, опираясь на условие задачи?"

