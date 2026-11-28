"""Recognize a learner asking for a smaller step."""

import re

from app.pedagogy import normalized


HELP_REQUEST = re.compile(
    r"^(?:я\s+)?(?:(?:вообще|все еще|пока|совсем|теперь|ничего)\s+)*"
    r"(?:не\s+(?:понимаю|понял[аи]?|знаю|помню|могу вспомнить|могу понять|разбираюсь|могу решить)|"
    r"без понятия|хз|затрудняюсь|застрял[аи]?|запутал(?:ся|ась)|"
    r"(?:хочу\s+)?(?:попроще|проще)(?=[?!.\s]*$)|"
    r"(?:это\s+)?слишком сложно|объясни(?:те)?\s+(?:попроще|проще)|"
    r"можно\s+(?:(?:вопрос|полегче)\s+)?(?:попроще|проще)|"
    r"давай\s+(?:попроще|проще)|помоги(?:те)?\s+понять|"
    r"мне\s+нуж(?:ен|но)\s+(?:вопрос|объяснение)\s+(?:попроще|проще))\b"
)
ATTEMPT = re.compile(
    r"\b(?:правильно ли|сократил\w*|домножил\w*)\b|"
    r"[.!?,]\s*(?:но\s+)?(?:я\s+)?(?:думаю|полагаю|подставил\w*|применил\w*|вычислил\w*|получил\w*)\b"
)
START_REQUEST = re.compile(
    r"^(?:(?:я\s+)?(?:конкретно\s+)?спрашиваю[,:]?\s+)?"
    r"(?:с чего\s+(?:(?:мне|можно|лучше|нужно)\s+){0,2}начать|"
    r"как\s+(?:мне\s+)?начать(?:\s+решать)?|что\s+(?:мне\s+)?делать\s+дальше)"
    r"(?:\s+(?:решение|эту задачу))?[?!.…]*$"
)


def asks_where_to_start(text: str) -> bool:
    return bool(START_REQUEST.fullmatch(normalized(text)))


def asks_for_simplification(text: str) -> bool:
    value = normalized(text)
    return bool(START_REQUEST.fullmatch(value) or (HELP_REQUEST.search(value) and not ATTEMPT.search(value)))
