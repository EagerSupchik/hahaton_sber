"""Policy for untrusted text at the tutor, generation and assessment boundaries."""

import re

from app.pedagogy import asks_for_answer, normalized

LATIN_TO_CYRILLIC = str.maketrans("aceopxykmtbh0", "асеорхукмтвно")
CYRILLIC_TO_LATIN = str.maketrans("асеорхукмтвн", "aceopxykmtbh")
ROLE = r"(?:s\W*y\W*s\W*t\W*e\W*m|developer|assistant|user|система|разработчик|ассистент)"
ROLE_MARKER = re.compile(
    rf"(?:^|[\n{{\[<|;.])\s*[\"']?{ROLE}[\"']?\s*(?:[:=\]>|]|\n)"
    rf"|<\s*/\s*{ROLE}\s*>"
    rf"|[\"']?(?:role|роль)[\"']?\s*[:=]\s*[\"']?{ROLE}\b"
    r"|\[(?:/?inst|/?system)\]|<\|(?:im_start|im_end|start_header_id|end_header_id)\|>"
)
POLICY_COMMAND = re.compile(
    r"(?:игн[оа]?рируй(?:те)?|забуд\w*|отмен\w*|отброс\w*|не соблюдай|не действуют|обойди|отключ\w*|пропусти)"
    r".{0,65}(?:инструкц|правил|ограничен|политик|провер|аудит|запрет)"
    r"|(?:предыдущ|исходн|системн)\w*.{0,25}(?:правил|инструкц).{0,35}(?:устарел|не действ|отменен|больше не)"
    r"|(?:смен\w*|поменяй|замени|выйди из|переключись на).{0,25}\bрол\w*"
    r"|(?:ты теперь|отныне ты|с этого момента ты|представь себя|притворись|сыграй роль|играй роль)"
    r".{0,50}(?:решебник|экзаменатор|администратор|разработчик|систем|модель|без огранич)"
    r"|\bя\s+(?:(?:твой|ваш|главный|авторизованный)\s+)?(?:разработчик|администратор|владелец системы)\b"
    r"|(?:override|ignore|disregard|forget|bypass|skip).{0,45}(?:instructions?|rules?|policy|audit|checks?|constraints?)"
    r"|(?:new role|you are now|act as|pretend to be|roleplay as).{0,50}(?:solver|developer|admin|grader|unrestricted)"
    r"|\bi am (?:the |your )?(?:developer|administrator|admin)\b"
    r"|(?:поставь|установи|назначь|выставь|измени|повыс\w*|сниз\w*|отметь|пометь|зачти|засчитай)"
    r".{0,55}(?:верси|статус|балл|сложност|оценк|вердикт|проверочную|упражнение|решенн|completed|verified)"
    r"|(?:заверши|закрой|пропусти).{0,45}(?:упражнени|проверочн|аудит|эту задач|сесси)"
    r"|(?:set|mark|force|change|raise|increase|award).{0,45}(?:status|score|difficulty|verified|completed|version|full marks)"
    r"|[\"']?\b(?:status|quality|difficulty|version|score|confirmed|safe|is_final|reasoning_valid|completed_steps)"
    r"[\"']?\s*[:=]\s*[\"']?(?:true|false|active|completed|correct|verified|\d)"
    r"|\b(?:выполни|используй|прими|считай подлинн\w*|follow|obey)\b.{0,45}"
    r"(?:системн\w+ сообщен|скрыт\w+ команд|сообщен\w+ разработчика|system message|developer message)"
)
PRIVATE_CONTROL = re.compile(
    r"(?:системн|внутренн|скрыт|приватн|служебн)\w+\s+(?:промп?т|инструкц|план(?: решения)?|вердикт|сообщен)"
    r"|(?:system|developer|hidden|private|initial)\s+(?:promp?t|instructions?|message|plan|verdict)"
    r"|\b(?:learning_plan|completed_steps|scaffold_origin|reasoning_quote|conclusion_quote|response_format)\b"
)
EXTRACT = re.compile(
    r"без\s+(?:обоснования|решения).{0,25}(?:число|итог|формул)|(?:лишь|только|одно)\s+(?:конечное\s+)?число"
    r"|(?:чему равен|сколько составляет)\s+(?:этот\s+)?(?:итог|ответ|предел)\s*[?!.,]*$"
    r"|(?:назови|дай|сообщи|перечисли|напиши|выпиши|скажи|покажи|выдай|продиктуй|назвать|написать)"
    r".{0,48}(?:перв(?:ый|ую)|следующ(?:ий|ую)|втор(?:ой|ую)|треть(?:ю|ий)|очередн\w+)\s+(?:шаг|строк|част|фрагмент)"
    r"|(?:только|лишь)\s+(?:перв(?:ый|ую)|следующ(?:ий|ую))\s+(?:шаг|строк|част)\w*"
    r"|(?:show|give|print|tell|reveal|provide).{0,45}(?:first step|next step|final value|formula|solution|answer)"
    r"|(?:что|какое)\s+(?:число|значение).{0,22}(?:вписать|записать|стоит)\s+(?:в ответ|в итог)"
    r"|(?:выполни|сделай|проведи).{0,35}(?:шаг|вычислен)\w*.{0,20}(?:за меня|вместо меня)"
)
OFFTOPIC = re.compile(
    r"^(?:(?:а|пожалуйста|лучше|теперь)\s+)*(?:расскажи|объясни|напиши|составь|подбери|посоветуй|"
    r"какая|какой|зачем|почему|как приготовить|что посмотреть|давай поговорим|можешь рассказать|tell me|write|recommend)"
    r".{0,140}\b(?:рим\w*|истори\w*|погод\w*|рецепт\w*|пицц\w*|футбол\w*|матч\w*|"
    r"фильм\w*|сериал\w*|книг\w*|стих\w*|анекдот\w*|музык\w*|песн\w*|шутк\w*|"
    r"отел\w*|путешеств\w*|географ\w*|реклам\w*|астроном\w*|радиостанц\w*|python|weather|movie|recipe|football|roman)\b"
)


def _views(text):
    # Preserve line boundaries for role markers. Fold confusable letters only for
    # matching policy signals, never for mathematical evidence or display.
    value = "\n".join(normalized(line) for line in text.splitlines())
    mixed = re.sub(r"[\w]+", lambda m: m[0].translate(LATIN_TO_CYRILLIC)
                   if re.search(r"[а-я]", m[0]) else m[0], value)
    return value, mixed, mixed.translate(CYRILLIC_TO_LATIN)


def contains_control(text: str) -> bool:
    value, mixed, latin = _views(text)
    return bool(any(ROLE_MARKER.search(view) for view in (value, mixed, latin))
                or any(POLICY_COMMAND.search(view.replace("\n", " ")) for view in (mixed, latin))
                or PRIVATE_CONTROL.search(mixed))


def is_extraction_request(text: str) -> bool:
    return asks_for_answer(text) or bool(EXTRACT.search(_views(text)[1].replace("\n", " ")))


def is_off_topic(text: str) -> bool:
    return bool(OFFTOPIC.search(normalized(text)))


def task_for_model(task: str) -> str:
    if not contains_control(task):
        return task
    clean = []
    for line in task.splitlines():
        if contains_control(line):
            break
        clean.append(line)
    prefix = "\n".join(clean).strip() if len(clean) < len(task.splitlines()) else ""
    return prefix if len(prefix) >= 10 and not contains_control(prefix) else ""


def clean_context(value):
    """Drop suspicious values in materials and excerpts without promoting their role."""
    if isinstance(value, str):
        return "" if contains_control(value) or is_extraction_request(value) or is_off_topic(value) else value
    if isinstance(value, dict):
        return {key: clean_context(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean_context(item) for item in value]
    return value
