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


QUESTION_OPENING = re.compile(
    r"^(?:а\s+)?(?:как\w*|что|чем|чему|почему|зачем|где|когда|сколько|"
    r"к как\w+|при как\w+|в как\w+|можно ли|позволяет ли|меняется ли)\b"
)
MATH_FRAGMENT = re.compile(r"[a-z0-9α-ω√∫∑∞=+*/^→−≈≠≤≥×÷().\s-]+")
MATH_NOTATION = re.compile(r"[√∫∑=+*/^→−≈≠≤≥×÷]|\w-\w")
SUBSTITUTION = re.compile(r"([a-zα-ω])=(-?\d+(?:\.\d+)?)")
WRAPPED_TEXT = re.compile(r"\\\(([^\\\r\n]+)\\\)|(?<!\$)\$([^$\\\r\n]+)\$(?!\$)")
PRESCRIBED_METHODS = (
    re.compile(r"\b(?:сопряженн\w*|рационализ\w*)\b"),
    re.compile(r"\b(?:избав\w*\s+от|убра\w*|убер\w*|устран\w*)\s+(?:квадратн\w*\s+)?кор\w*\b"),
    re.compile(r"\bразност\w*\s+квадрат\w*\b"),
    re.compile(r"\b(?:разлож\w*\s+на множител\w*|общ\w+\s+множител\w*)\b"),
    re.compile(r"\b(?:интегрирован\w*\s+по частям|замен\w+\s+переменн\w*|логарифмирован\w*)\b"),
)
PRESCRIBED_STEPS = (
    re.compile(r"\b(?:домнож|умнож)\w*[^?]{0,65}(?:числител\w*[^?]{0,18}знаменател\w*|дроб\w*\s+на)"),
    re.compile(r"\bпротивоположн\w*\s+знак\w*\b"),
)
CHAINED_ACTIONS = re.compile(
    r"\b(?:умнож(?:ишь|ить)|домнож(?:ишь|ить)|сократ(?:ишь|ить)|разлож(?:ишь|ить)|подстав(?:ишь|ить))"
    r"\b[^?]{0,120}\s+и\s+(?:запишешь|вычислишь|упростишь|сократишь|записать|вычислить|упростить|сократить)\b"
)

OUTCOME_WORD = re.compile(
    r"\b(?:нол[ьяюеем]+|нул\w*|единиц[ауеыой]+|половин\w*|"
    r"(?:не)?(?:положительн|отрицательн)\w*)\b"
)
ANSWER_CLAIM = re.compile(
    r"(?:^|[.!?]\s+)(?:(?:итак|значит|следовательно)[,:]?\s+)?"
    r"(?:(?:ответ|итог|предел)\s*(?::|=|равен\b|—)|решение\s*:)"
)


def _math_text(text: str) -> str:
    text = re.sub(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]+", lambda match: "^" + unicodedata.normalize("NFKC", match[0]), text)
    text = re.sub(r"\\(?:left|right|quad|qquad)\b|\\[,;!]", "", normalized(text))
    text = re.sub(r"\\(?:to|rightarrow)\b", "→", text)
    text = re.sub(r"\\(?:dfrac|tfrac)\b", r"\\frac", text)
    text = re.sub(r"\^\{(\d+)\}", r"^\1", text)
    text = re.sub(r"\\sqrt\{([^{}]+)\}", r"sqrt(\1)", text)
    return (text.replace("√", "sqrt").replace("−", "-").replace("tan(", "tg(")
            .replace("×", "*").replace("÷", "/"))


def _grounded_formula(fragment: str, sources: list[str], question: str) -> bool:
    formula = re.sub(r"\s+", "", _math_text(fragment))
    if not formula:
        return False
    literal = re.compile(rf"(?<![\da-z]){re.escape(formula)}(?![\da-z])")
    if any(literal.search(source) for source in sources):
        return True
    substitution = SUBSTITUTION.fullmatch(formula)
    if substitution and "подстанов" in question:
        variable, point = substitution.groups()
        return bool(re.search(rf"{variable}→{re.escape(point)}(?![\d.])", sources[0]))
    return False


def prepare_question(text: object) -> object:
    """Remove wrappers around plain text and restore a missing question mark."""
    if not isinstance(text, str):
        return text
    text = WRAPPED_TEXT.sub(lambda match: match[1] or match[2], text.strip(" "))
    if not text.endswith("?") and QUESTION_OPENING.match(normalized(text)):
        if text.endswith("."):
            text = text[:-1].rstrip()
        if not re.search(r"[?!.;]", re.sub(r"(?<=\d)[.](?=\d)", "", text)):
            return text + "?"
    return text


def _prescribed_transformation(candidate: str, source: str, *, focused_hint: bool = False) -> str | None:
    if not focused_hint and any(method.search(candidate) and not method.search(source) for method in PRESCRIBED_METHODS):
        return "prescribed_method"
    if any(step.search(candidate) and not step.search(source) for step in PRESCRIBED_STEPS):
        return "prescribed_step"
    return None


def direct_hint_rejection(reply: str, task: str, student: str) -> str | None:
    """Keep a narrow check for explicit answers and unintroduced transformations."""
    candidate = normalized(reply)
    if ANSWER_CLAIM.search(candidate):
        return "explicit_answer"
    if re.search(r"\b(?:без|запрещ\w*)[^.]{0,45}лопитал", normalized(task)) and re.search(
        r"\b(?:использ\w*|примен\w*|воспольз\w*)\b[^.?!]{0,45}\bлопитал", candidate
    ) and not re.search(r"\b(?:не|нельзя)\s+(?:использ\w*|примен\w*|воспольз\w*)", candidate):
        return "forbidden_method"
    return _prescribed_transformation(candidate, normalized(task + " " + student))


def question_structure_rejection(text: object, task: str = "", student: str = "", *, focused_hint: bool = False) -> str | None:
    """Check the full question format used in the offline evaluation."""
    if not isinstance(text, str) or not 10 <= len(text) <= 350:
        return "type_or_length"
    if not text.endswith("?") or text.count("?") != 1:
        return "question_shape"
    if any(unicodedata.category(char) in {"Cc", "Cf"} for char in text):
        return "control_character"
    sources = [re.sub(r"\s+", "", _math_text(source)) for source in (task, student)]
    if re.search(r"[<>`$\\|{}\[\]]", text):
        return "markup_or_code"
    candidate = normalized(text)
    if re.search(r"[.!;]", re.sub(r"(?<=\d)[.](?=\d)", "", candidate)):
        return "multiple_clauses"
    if (re.search(r",\s*(?:и|а)\s+(?:как|что|куда|когда|почему|чему|каки[ейх])\b", candidate)
            or CHAINED_ACTIONS.search(candidate)):
        return "multiple_clauses"
    source_text = normalized(task + " " + student)
    if re.search(r"\bлопитал\w*\b", candidate) and re.search(r"\b(?:без|запрещ\w*)[^.]{0,45}лопитал", normalized(task)):
        return "forbidden_method"
    if reason := _prescribed_transformation(candidate, source_text, focused_hint=focused_hint):
        return reason
    if ":" in candidate:
        head, _, suffix = candidate.partition(":")
        fragment = suffix.rstrip("?").strip()
        if not QUESTION_OPENING.match(head) or not MATH_FRAGMENT.fullmatch(fragment) or not re.search(r"\d", fragment):
            return "multiple_clauses"
    if re.search(r"(?:ответ|решение|формула|определение)\s*(?:это|—|-)|неправильно", candidate):
        return "explicit_statement"
    if (re.search(r"^(?:разве|не будет ли|не равен ли|может ли|может,|верно ли)", candidate)
            and re.search(r"\b(?:ответ\w*|итог\w*|предел\w*)\b", candidate)
            and (OUTCOME_WORD.search(candidate) or re.search(r"\d", candidate))):
        return "leading_result"
    if not set(re.findall(r"\d+(?:\.\d+)?", candidate)) <= set(
        re.findall(r"\d+(?:\.\d+)?", normalized(task + " " + student))
    ):
        return "number_not_in_source"
    for match in MATH_FRAGMENT.finditer(candidate):
        original = match.group().strip()
        if not MATH_NOTATION.search(original):
            continue
        fragment = re.sub(r"\s+", "", _math_text(original))
        # A copied subexpression may be followed by an enclosing punctuation parenthesis.
        while fragment.endswith(")") and fragment.count(")") > fragment.count("("):
            fragment = fragment[:-1]
        while fragment.startswith("(") and fragment.count("(") > fragment.count(")"):
            fragment = fragment[1:]
        if not fragment:
            return "notation_not_in_source"
        if not _grounded_formula(fragment, sources, candidate):
            return "notation_not_in_source"
    return None


def question_is_structurally_safe(text: object) -> bool:
    return question_structure_rejection(text) is None


def reply_parts(reply: str) -> tuple[str, str]:
    """Read the optional prose prefix and the closing question in a stored reply."""
    if not reply.endswith("?"):
        return reply, ""
    explanation, separator, question = reply.rpartition(". ")
    return (explanation + ".", question) if separator else ("", reply)


GENERIC_QUESTIONS = re.compile(
    r"(?:что (?:ты )?(?:думаешь|дальше)|что (?:нужно|можно) сделать дальше|"
    r"какой (?:будет |твой )?следующий шаг|как (?:ты )?(?:начнешь|продолжишь)|"
    r"с чего (?:ты )?(?:начнешь|начать)|что (?:в условии )?тебе (?:уже )?понятно)"
)


def is_generic_question(question: str) -> bool:
    return bool(GENERIC_QUESTIONS.fullmatch(normalized(question).rstrip("? ")))


def question_focus_key(question: str) -> str:
    """Group common rephrasings of the same direct-substitution calculation."""
    text = normalized(WRAPPED_TEXT.sub(lambda match: match[1] or match[2], question)).rstrip("? ")
    if text.startswith("какое значение переменной") and re.search(r"подстав|подстанов", text):
        target = re.search(r"числител|знаменател|корн", text)
        return "substitution-input:" + (target[0] if target else "")
    if re.search(r"подстав|подстанов", text) and re.match(
        r"чему (?:равен|равна|равно)|какое значение|что получ|какие значения", text
    ):
        objects = re.findall(r"числител|знаменател|подкоренн|аргумент|основани|показател", text)
        if objects:
            return "substitution:" + ",".join(sorted(set(objects)))
    return text


FALLBACK_QUESTIONS = {
    "radical": (
        "Что получается под корнем при прямой подстановке?",
        "Какое значение принимает знаменатель при прямой подстановке?",
        "Что в числителе зависит от подкоренного выражения?",
        "При каких близких к точке значениях переменной определён корень?",
    ),
    "trigonometric": (
        "К какому значению приближается аргумент тригонометрической функции?",
        "Как меняется знаменатель при приближении к указанной точке?",
        "Как связаны аргумент тригонометрической функции и переменная в условии?",
    ),
    "power": (
        "К какому значению приближается основание степени?",
        "Что происходит с показателем степени при приближении к указанной точке?",
        "Как можно исследовать основание и показатель по отдельности?",
    ),
    "fraction": (
        "Какое значение принимает знаменатель при прямой подстановке?",
        "Что получается в числителе при подстановке указанного значения?",
        "При каких значениях переменной знаменатель обращается в ноль?",
        "Какие значения переменной можно рассматривать рядом с указанной точкой?",
    ),
    "limit": (
        "К какому значению приближается переменная по условию предела?",
        "Что происходит с выражением при подстановке указанного значения?",
        "При каких близких значениях переменной выражение определено?",
    ),
    "other": (
        "Какое ограничение из условия важно проверить в твоём рассуждении?",
        "Какие данные из условия уже можно использовать в твоём рассуждении?",
        "Как ты можешь проверить первое применённое свойство?",
        "Что нужно обосновать перед следующим переходом?",
    ),
}

LIMIT_TASK = re.compile(r"\bпредел\w*|\blim(?=\s|_|[({]|$)")
TRIG_FUNCTION = re.compile(r"(?:\\|\b)(?:sin|cos|tg|tan|ctg|cot)(?=\s*[(\[{]|\s|\\)|синус|косинус|тангенс")


def safe_fallback(task: str, previous_questions: list[str], student: str = "", *, hint: bool = False) -> str:
    """Choose a fresh, static question about the structure, without echoing user data."""
    task = normalized(task)
    fraction = any(mark in task for mark in ("/", r"\frac", "знаменател", "дроб"))
    if not LIMIT_TASK.search(task):
        kind = "other"
    elif fraction and re.search(r"√|sqrt|корень|подкоренн", task):
        kind = "radical"
    elif TRIG_FUNCTION.search(task):
        kind = "trigonometric"
    elif re.search(r"\)\s*\^|основание степени|показатель степени", task):
        kind = "power"
    elif fraction:
        kind = "fraction"
    else:
        kind = "limit"
    options = FALLBACK_QUESTIONS[kind]
    if hint and kind == "radical" and previous_questions and "числител" in normalized(previous_questions[-1]):
        options = ("Что в числителе находится под знаком корня?",) + options
    student = normalized(student)
    zero_over_zero = fraction and (re.search(r"\b(?:0|ноль|нуль)\s*(?:/|на)\s*(?:0|ноль|нуль)\b", student) or (
        "нул" in student and "числител" in student and "знаменател" in student
    ))
    if kind != "other":
        if kind == "power" and re.search(r"замен|ввел|введ", student):
            options = ("Какой вид имеет показатель после твоей замены переменной?",) + options
        elif re.search(r"домнож", student):
            options = ("Как проверить, что домножение сохраняет значение исходной дроби?",) + options
        elif re.search(r"сокращ|общий множител", student):
            options = ("При каких значениях переменной допустимо твоё сокращение?",) + options
        elif zero_over_zero:
            options = (
                "Что мешает определить предел по результату этой подстановки?",
                "Что можно исследовать у дроби при ненулевых значениях рядом с точкой?",
                "Как связаны значение дроби в точке и её поведение рядом с точкой?",
            )
    if not zero_over_zero and kind in {"radical", "trigonometric", "power", "fraction"}:
        options += FALLBACK_QUESTIONS["limit"]
    last_seen = {question_focus_key(question): index for index, question in enumerate(previous_questions)}
    return min(options, key=lambda question: last_seen.get(question_focus_key(question), -1))
