"""Recognize requests for help in Telegram."""

import re

from app.pedagogy import asks_for_answer, normalized


_CHECK_IN = re.compile(r"(?:эй|ау|алло|привет|ты тут|ты здесь|слышишь меня)")
_ALTERNATE = re.compile(
    r"\b(?:другой вопрос|другим способом|другой подход|по[ -]другому|иначе|еще как|как еще)\b"
)
_SUPPORT = re.compile(
    r"\b(?:(?P<stuck>не знаю|не понимаю|не получается|никакую|никакой|никак|застрял[аи]?)"
    r"|(?P<hint>намекни(?:те)?|подскажи(?:те)?|помоги(?:те)?|подсказк[ауие]|попроще|реши сам))\b"
)
_MATH_STEP = re.compile(
    r"^[+−-]?\d+(?:[.,]\d+)?(?:[,.;:]|$)|[a-zа-я0-9²³)]\s*[=≈]\s*\S"
    r"|\b(?:получается|получилось|выходит)\s+(?:[+−-]?\d+|ноль|единица)\b"
)


def support_request(text: str) -> str | None:
    phrase = normalized(text).strip(" .!?…")
    if _CHECK_IN.fullmatch(phrase):
        return "check-in"
    if len(phrase) > 180 or asks_for_answer(phrase):
        return None
    if _ALTERNATE.search(phrase):
        return "alternate"
    request = _SUPPORT.search(phrase)
    if request and not _MATH_STEP.search(phrase[:request.start()].rstrip()):
        return request.lastgroup
    return None
