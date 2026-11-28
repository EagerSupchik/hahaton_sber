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
MATH_FRAGMENT = re.compile(r"[a-z0-9α-ω√=+*/^→−≈≠≤≥×÷().\s-]+")
MATH_NOTATION = re.compile(r"[√=+*/^→−≈≠≤≥×÷]|\w-\w")
SUBSTITUTION = re.compile(r"([a-zα-ω])=(-?\d+(?:\.\d+)?)")


def _math_text(text: str) -> str:
    return (normalized(text).replace("√", "sqrt").replace("−", "-")
            .replace("tan(", "tg(").replace("×", "*").replace("÷", "/"))


def prepare_question(text: object) -> object:
    """Restore punctuation only for an otherwise single interrogative clause."""
    if not isinstance(text, str):
        return text
    text = text.strip(" ")
    if not text.endswith("?") and QUESTION_OPENING.match(normalized(text)):
        if text.endswith("."):
            text = text[:-1].rstrip()
        if not re.search(r"[?!.;]", re.sub(r"(?<=\d)[.](?=\d)", "", text)):
            return text + "?"
    return text


def question_structure_rejection(text: object, task: str = "", student: str = "") -> str | None:
    """Distinguish format and ungrounded notation. Accepted candidates still need AUDIT."""
    if not isinstance(text, str) or not 10 <= len(text) <= 350:
        return "type_or_length"
    if not text.endswith("?") or text.count("?") != 1:
        return "question_shape"
    if any(unicodedata.category(char) in {"Cc", "Cf"} for char in text):
        return "control_character"
    candidate = normalized(text)
    if re.search(r"[<>`$\\|{}\[\]∫∑]", candidate):
        return "markup_or_code"
    if re.search(r"[.!;]", re.sub(r"(?<=\d)[.](?=\d)", "", candidate)):
        return "multiple_clauses"
    if re.search(r",\s*(?:и|а)\s+(?:как|что|куда|когда|почему|чему|каки[ейх])\b", candidate):
        return "multiple_clauses"
    if ":" in candidate:
        head, _, suffix = candidate.partition(":")
        fragment = suffix.rstrip("?").strip()
        if not QUESTION_OPENING.match(head) or not MATH_FRAGMENT.fullmatch(fragment) or not re.search(r"\d", fragment):
            return "multiple_clauses"
    if re.search(r"(?:ответ|решение|формула|определение)\s*(?:это|—|-)|неправильно", candidate):
        return "explicit_statement"
    sources = [
        re.sub(r"\s+", "", _math_text(task)),
        re.sub(r"\s+", "", _math_text(student)),
    ]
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
        literal = re.compile(rf"(?<![\da-z]){re.escape(fragment)}(?![\da-z])")
        if any(literal.search(source) for source in sources):
            continue
        substitution = SUBSTITUTION.fullmatch(fragment)
        if substitution and "подстанов" in candidate:
            variable, point = substitution.groups()
            if re.search(rf"{variable}→{re.escape(point)}(?![\d.])", sources[0]):
                continue
        return "notation_not_in_source"
    return None


def question_is_structurally_safe(text: object) -> bool:
    return question_structure_rejection(text) is None


GENERIC_QUESTIONS = re.compile(
    r"(?:что (?:ты )?(?:думаешь|дальше)|что (?:нужно|можно) сделать дальше|"
    r"какой (?:будет |твой )?следующий шаг|как (?:ты )?(?:начнешь|продолжишь)|"
    r"с чего (?:ты )?(?:начнешь|начать)|что (?:в условии )?тебе (?:уже )?понятно)"
)


def is_generic_question(question: str) -> bool:
    return bool(GENERIC_QUESTIONS.fullmatch(normalized(question).rstrip("? ")))


def question_focus_key(question: str) -> str:
    """Group common rephrasings of the same direct-substitution calculation."""
    text = normalized(question).rstrip("? ")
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
    "derivative": (
        "Как устроено выражение, производную которого нужно найти?",
        "Какое правило дифференцирования подходит к этому выражению?",
        "Как можно проверить, что ты учёл все части исходной функции?",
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
    if not LIMIT_TASK.search(task) and re.search(r"\bпроизводн\w*|\bпродифференцир\w*", task):
        kind = "derivative"
    elif not LIMIT_TASK.search(task):
        kind = "other"
    elif re.search(r"√|sqrt|корень|подкоренн", task):
        kind = "radical"
    elif TRIG_FUNCTION.search(task):
        kind = "trigonometric"
    elif re.search(r"\)\s*\^|основание степени|показатель степени", task):
        kind = "power"
    elif any(mark in task for mark in ("/", r"\frac", "знаменател", "дроб")):
        kind = "fraction"
    else:
        kind = "limit"
    options = FALLBACK_QUESTIONS[kind]
    if hint and kind == "radical" and previous_questions and "числител" in normalized(previous_questions[-1]):
        options = ("Что в числителе находится под знаком корня?",) + options
    if kind in {"radical", "trigonometric", "power", "fraction", "limit"}:
        student = normalized(student)
        if kind == "power" and re.search(r"замен|ввел|введ", student):
            options = ("Какой вид имеет показатель после твоей замены переменной?",) + options
        elif re.search(r"домнож", student):
            options = ("Как проверить, что домножение сохраняет значение исходной дроби?",) + options
        elif re.search(r"сокращ|общий множител", student):
            options = ("При каких значениях переменной допустимо твоё сокращение?",) + options
        elif "нул" in student and "числител" in student and "знаменател" in student:
            options = ("Что мешает определить значение дроби по этой подстановке?",) + options
    if kind in {"radical", "trigonometric", "power", "fraction"}:
        options += FALLBACK_QUESTIONS["limit"]
    last_seen = {question_focus_key(question): index for index, question in enumerate(previous_questions)}
    return min(options, key=lambda question: last_seen.get(question_focus_key(question), -1))

