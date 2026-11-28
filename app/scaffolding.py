"""Ask one progressively smaller question about the current operation."""

import re

from app.pedagogy import normalized, question_focus_key


HELP_REQUEST = re.compile(
    r"^(?:я\s+)?(?:(?:вообще|все еще|пока|совсем)\s+)?"
    r"(?:не\s+(?:понимаю|знаю|могу понять|разбираюсь)|"
    r"(?:это\s+)?слишком сложно|объясни(?:те)?\s+(?:попроще|проще)|"
    r"можно\s+(?:(?:вопрос|полегче)\s+)?(?:попроще|проще)|"
    r"давай\s+(?:попроще|проще)|помоги(?:те)?\s+понять|"
    r"мне\s+нуж(?:ен|но)\s+(?:вопрос|объяснение)\s+(?:попроще|проще))\b"
)
ATTEMPT = re.compile(r"\b(?:но|правильно ли|получил\w*|получается|сократил\w*|домножил\w*)\b|[=→]")


def asks_for_simplification(text: str) -> bool:
    value = normalized(text)
    return bool(HELP_REQUEST.search(value) and not ATTEMPT.search(value))


# The first question names one prerequisite. Later questions ask for smaller inputs.
# None introduce a transformation, formula, or result.
LADDERS = {
    "substitution_input": (
        "Где в условии указано, к какому значению стремится переменная?",
        "Какой символ в условии обозначает переменную?",
    ),
    "numerator_value": (
        "Какое значение переменной нужно подставить в числитель?",
        "Где в условии указано, к какому значению стремится переменная?",
        "Какое обозначение переменной ты видишь в числителе?",
    ),
    "denominator_value": (
        "Какое значение переменной нужно подставить в знаменатель?",
        "Где в условии указано, к какому значению стремится переменная?",
        "Какое обозначение переменной ты видишь в знаменателе?",
    ),
    "both_parts": (
        "Что получится при подстановке только в числитель?",
        "Какое значение переменной нужно подставить в числитель?",
        "Какое обозначение переменной ты видишь в числителе?",
    ),
    "radicand": (
        "Какое выражение находится под знаком корня?",
        "Какое обозначение переменной ты видишь под корнем?",
        "Где в условии указано, к какому значению стремится эта переменная?",
    ),
    "factorization": (
        "Какие отдельные слагаемые ты видишь в выражении, которое нужно разложить?",
        "Какое из этих слагаемых содержит переменную?",
        "Каким знаком разделены слагаемые в выражении?",
    ),
    "cancellation": (
        "Какой множитель присутствует в обеих частях дроби?",
        "Где в записи находится знаменатель?",
    ),
    "equivalence": (
        "Какую часть дроби ты уже проверил после своего действия?",
        "Где в записи находится эта часть дроби?",
    ),
    "domain": (
        "Какую часть выражения нужно проверить перед подстановкой?",
        "Где в выражении стоит знаменатель или аргумент, о котором мы говорим?",
    ),
    "argument": (
        "Какое выражение записано в скобках после названия функции?",
        "Какое обозначение переменной ты видишь внутри скобок?",
    ),
    "exponent": (
        "Как записан показатель степени в твоём выражении?",
        "Где в записи расположен показатель степени?",
    ),
    "base": (
        "Как записано основание степени в твоём выражении?",
        "Где в записи расположено основание степени?",
    ),
}

BASIC = (
    "Какая часть последнего вопроса непонятна?",
    "Смысл какого обозначения стоит проверить прежде всего?",
    "Какой предмет из условия мы сейчас рассматриваем?",
    "Какой фрагмент условия относится к тому, что тебя затрудняет?",
)


def _goal(question: str) -> str:
    words = normalized(question)
    if words.startswith(("какое значение переменной", "где в условии указано")):
        return "substitution_input"
    # A requested value is simpler than an algebraic operation on an expression.
    if "подстав" in words or "подстанов" in words:
        if "числител" in words and "знаменател" in words:
            return "both_parts"
        if "числител" in words:
            return "numerator_value"
        if "знаменател" in words:
            return "denominator_value"
        if "корн" in words:
            return "radicand"
        return "substitution_input"
    if re.search(r"разлож|факторизац", words):
        return "factorization"
    if "домнож" in words or "сохраняет значение" in words:
        return "equivalence"
    if "сокращ" in words:
        return "cancellation"
    if re.search(r"област.{0,15}определ|определено|обращается в ноль", words):
        return "domain"
    if re.search(r"под\s+корнем|подкоренн|знак.{0,8}корня", words):
        return "radicand"
    if re.search(r"аргумент|синус|косинус|тангенс", words):
        return "argument"
    if "показател" in words:
        return "exponent"
    if "основани" in words:
        return "base"
    if "числител" in words:
        return "numerator_value"
    if "знаменател" in words:
        return "denominator_value"
    return "unspecified"


def simpler_question(origin: str, depth: int, recent: list[str]) -> tuple[str, int, str]:
    goal = _goal(origin)
    ladder = LADDERS.get(goal, ()) + BASIC
    seen = {question_focus_key(question) for question in recent}
    for index in range(depth, len(ladder)):
        question = ladder[index]
        if question_focus_key(question) not in seen:
            return question, index + 1, goal
    last_seen = {question_focus_key(question): index for index, question in enumerate(recent)}
    basic = min(BASIC, key=lambda question: last_seen.get(question_focus_key(question), -1))
    return basic, len(ladder), goal
