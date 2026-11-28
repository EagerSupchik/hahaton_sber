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
    r"как\s+(?:мне\s+)?начать(?:\s+решать)?)"
    r"(?:\s+(?:решение|эту задачу))?[?!.…]*$"
)
CONTINUE_REQUEST = re.compile(r"(?:а\s+)?(?:что\s+(?:(?:мне\s+)?делать\s+)?дальше|как\s+(?:мне\s+)?продолжить|дальше)")
CLARIFICATION = re.compile(
    r"(?:что (?:ты )?имеешь в виду|что от меня требуется|что (?:именно )?нужно сделать(?: с [^?!.=→]{1,60})?|"
    r"(?:я )?не понимаю (?:твой |этот |предыдущий )?вопрос|"
    r"что означает (?:это|такое) [^?!.]{1,80}|куда (?:именно )?(?:мне )?(?:нужно )?подставить [^?!.]{1,80}|"
    r"что (?:мне )?(?:надо|нужно) (?:указать|написать|обосновать|описать)(?: в ответе)?|"
    r"(?:как (?:мне )?оформить (?:ответ|решение)|в каком виде (?:нужно )?(?:сдать|записать) (?:ответ|решение))|"
    r"(?:нужно|надо) ли (?:мне )?(?:писать|показывать|обосновывать|объяснять) (?:ход решения|рассуждение|все шаги|ответ))"
)
PURPOSE = re.compile(r"(?:а )?(?:почему мы (?:это|так) делаем|зачем (?:нужен этот шаг|мы это делаем)|"
                     r"какая цель (?:этого|текущего) шага|зачем (?:сейчас )?[^?!.]{1,80})")
FEEDBACK = re.compile(r"^(?:а )?(?:(?:правильно|верно) ли (?:я )?|я (?:правильно|верно) )"
                      r"(?:рассуждаю|понял[аи]?|сделал[аи]?|решил[аи]?|получил[аи]?|сократил[аи]?)\b")
SIMPLIFY_EXPLANATION = re.compile(r"^(?:объясни(?:те)?|переформулируй(?:те)?)\s+(?:попроще|проще)\b")


def dialogue_intent(text: str) -> str:
    value = normalized(text).strip(" ?!.…")
    if CONTINUE_REQUEST.fullmatch(value):
        return "continue"
    # Match clarification-only turns, so an answer followed by a question still gets assessed.
    if CLARIFICATION.fullmatch(value):
        return "clarify"
    if PURPOSE.fullmatch(value):
        return "purpose"
    if FEEDBACK.search(value):
        return "feedback" if FEEDBACK.fullmatch(value) else "check_attempt"
    if SIMPLIFY_EXPLANATION.search(value) and not ATTEMPT.search(value):
        return "simplify"
    return "practice"


def asks_where_to_start(text: str) -> bool:
    return bool(START_REQUEST.fullmatch(normalized(text)))


def asks_for_simplification(text: str) -> bool:
    value = normalized(text)
    return bool(START_REQUEST.fullmatch(value) or (HELP_REQUEST.search(value) and not ATTEMPT.search(value)))
