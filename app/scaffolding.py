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

GOAL_EXPLANATIONS = {
    "substitution_input": "Сейчас достаточно найти в условии, какое значение относится к переменной.",
    "numerator_value": "Сейчас рассматриваем только верхнюю часть дроби.",
    "denominator_value": "Сейчас рассматриваем только нижнюю часть дроби.",
    "both_parts": "Сейчас рассматриваем части дроби по отдельности.",
    "radicand": "Вопрос относится к тому, что записано внутри корня.",
    "factorization": "Нас интересует строение выражения, которое обсуждали в прошлом вопросе.",
    "cancellation": "Нас интересует, при каких условиях допустимо твоё сокращение.",
    "equivalence": "Нас интересует, сохраняется ли значение выражения после твоего действия.",
    "domain": "Нас интересует, при каких значениях можно работать с этим выражением.",
    "argument": "Сейчас рассматриваем выражение, к которому применяется функция.",
    "exponent": "Сейчас рассматриваем показатель степени отдельно от основания.",
    "base": "Сейчас рассматриваем основание степени отдельно от показателя.",
}
STEP_PURPOSES = {
    "numerator_value": "Так проверяем, что происходит с дробью при прямой подстановке.",
    "denominator_value": "Так проверяем, подходит ли прямая подстановка для этой дроби.",
    "both_parts": "Так проверяем, подходит ли прямая подстановка для этой дроби.",
    "radicand": "Так выясняем, что происходит с выражением внутри корня при подстановке.",
}

# Independent examples. Their answers are used only by the server and never
# enter the model history or the evidence for the original problem.
PREREQUISITES = {
    "radical": (("Чему равен корень из девяти?", ("3", "три")),
                ("Чему равен корень из четырёх?", ("2", "два", "двум")),
                ("Чему равен корень из единицы?", ("1", "один", "единица", "единице"))),
    "rational": (("Чему равно три минус два?", ("1", "один", "единица")),
                 ("Чему равно два минус два?", ("0", "ноль", "нуль")),
                 ("Как называется нижняя часть дроби?", ("знаменатель", "знаменателем"))),
}
DEFAULT_PREREQUISITES = (
    ("Какой буквой обозначена переменная в записи икс плюс один?", ("x", "х", "икс")),
    ("Чему равно два плюс один?", ("3", "три")),
    ("Чему равно один плюс один?", ("2", "два")),
)
PREREQUISITE_PAUSE = ("Остановимся на этой предпосылке. Можно вернуться к ней позже или открыть другую учебную задачу.")
PROBE_AFTER = 3


def prerequisite(plan, origin, index):
    goal = _goal(origin)
    topic = plan.get("topic") if plan else None
    family = "radical" if goal == "radicand" else topic
    probes = PREREQUISITES.get(family, DEFAULT_PREREQUISITES)
    return probes[index] if 0 <= index < len(probes) else None


def answers_prerequisite(text, answers):
    value = normalized(text).strip(".!? ")
    return value.removeprefix("ответ: ").removeprefix("получается ") in answers


def goal_explanation(question: str, *, purpose: bool = False) -> str:
    goal = _goal(question)
    if goal == "unspecified" and "ограничени" in normalized(question):
        goal = "domain"
    if purpose and goal in STEP_PURPOSES:
        return STEP_PURPOSES[goal]
    return GOAL_EXPLANATIONS.get(goal, "Достаточно пояснить действие из предыдущего вопроса.")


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
