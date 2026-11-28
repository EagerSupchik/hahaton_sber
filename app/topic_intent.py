"""Deterministic routing for Russian learning requests."""

import re
from dataclasses import dataclass

from app.dialogue_security import contains_control
from app.pedagogy import normalized


TOPIC_ALIASES = {
    "limits": r"\b(?:предел\w*|придел\w*|прeдел\w*|замечательн\w* предел\w*|лопитал\w*)\b",
    "derivatives": r"\b(?:производн\w*|произв[оа]дн\w*|дифференцир\w*)\b",
    "integrals": r"\b(?:инте(?:г|к)рал\w*|первообразн\w*|интегриров\w*)\b",
    "differential_equations": r"\b(?:дифф(?:еренциальн\w*)?\s*уравн\w*|диффур\w*|оду)\b",
}
GAPS = (
    ("remarkable", r"\bвтор\w+ замечательн|e\s*\^|основани\w* и показател"),
    ("trigonometric", r"\bперв\w+ замечательн|тригонометр|аргумент\w* синус|нормиров"),
    ("trigonometric", r"замечательн\w* предел\w*"),
    ("radical", r"сопряж|рационализ|подкоренн|предел\w* с корн|иррациональн"),
    ("rational", r"неопредел|0\s*/\s*0|сокращ|разложен|рациональн|знаменател"),
)

COMMAND = re.compile(r"\b(?:реши|решите|вычисли|вычислите|найди|найдите|посчитай|докажи|докажите|обоснуй)\b")
MATH = re.compile(r"(?:[=→√∫^]|->|\blim\s*[(\[]|[a-z0-9]\s*[/+*−-]\s*[a-z0-9])")
LECTURE = re.compile(r"лекци|конспект|прикрепл|приложенн\w+ (?:файл|материал)")
NON_MATH = re.compile(r"\b(?:физик\w*|хими\w*|биологи\w*|истори\w*|географи\w*|английск\w*|рецепт\w*|погод\w*|фильм\w*|python|программирован\w*)\b")


@dataclass(frozen=True)
class Intent:
    kind: str
    topic_id: str | None = None
    subtopic_id: str | None = None
    task: str | None = None
    needs_attachment: bool = False


def identify_intent(text: str, *, previous_topic: str | None = None, lecture_text: str | None = None) -> Intent:
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 4000:
        raise ValueError("Введите запрос от 1 до 4000 символов")
    if lecture_text is not None and (not isinstance(lecture_text, str) or len(lecture_text) > 12000):
        raise ValueError("Некорректный текст лекции")
    words = normalized(text).replace("дифур", "диффур")
    if contains_control(text):
        return Intent("clarification")
    source = normalized(lecture_text) if lecture_text and not contains_control(lecture_text) else ""
    matches = [topic for topic, pattern in TOPIC_ALIASES.items() if re.search(pattern, words)]
    matched_gap = next((key for key, pattern in GAPS if re.search(pattern, words)), None)
    topic = matches[0] if len(matches) == 1 else None
    if len(matches) > 1:
        return Intent("clarification")
    if NON_MATH.search(words) and topic is None:
        return Intent("out_of_domain")
    if LECTURE.search(words):
        if not topic and source:
            candidates = [key for key, pattern in TOPIC_ALIASES.items() if re.search(pattern, source)]
            topic = candidates[0] if len(candidates) == 1 else None
        gap = matched_gap or next((key for key, pattern in GAPS if re.search(pattern, source)), None)
        return Intent("lecture", topic, gap, needs_attachment=not bool(source))
    if MATH.search(words) and (COMMAND.search(words) or words.startswith(("lim", "предел ", "∫"))):
        return Intent("solve_task", topic, matched_gap, text.strip())
    if "задач" in words and (
        COMMAND.search(words) or re.search(r"решать\s+(?:конкретн\w+\s+)?(?:математическ\w+\s+)?задач", words)
    ):
        return Intent("solve_task", topic)
    if re.search(r"повтор|освеж|вспомн", words):
        if not topic and re.search(r"предыдущ|прошл|эту тем", words):
            topic = previous_topic
        return Intent("review", topic, matched_gap) if topic else Intent("clarification")
    if re.search(r"контрольн|экзамен|зач[её]т|(?:подготов|готовлюсь).{0,24}(?:предел|производ|интеграл|дифф)", words):
        return Intent("test_prep", topic, matched_gap) if topic else Intent("clarification")
    if re.search(r"диагност|провер.{0,22}(?:знани|себя|поним)|насколько.{0,12}(?:знаю|понимаю)", words):
        if not topic and not re.search(r"математик", words):
            topic = previous_topic
        return Intent("diagnosis", topic, matched_gap) if topic else Intent("clarification")
    if matched_gap and not topic:
        topic = "limits"
    if topic:
        deeper = bool(matched_gap or re.search(r"знаю основ|углуб|сложн|пробел|не понимаю именно|путаю", words))
        return Intent("deepening" if deeper else "learn", topic, matched_gap)
    return Intent("clarification")
