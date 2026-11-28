"""Grade a sealed submission with the existing assessment and completion prompts."""

import re
from fractions import Fraction

from app import prompts
from app.assessment_tasks import Exercise, canonical_result
from app.gigachat import ProviderFormatError
from app.models import Assessment, FINAL_RESULT_MARKER


FINAL_MARKER = re.compile(FINAL_RESULT_MARKER + r"([^\s.!;][^\n.!;]*)", re.I)
EXPLICIT_RESULT = re.compile(r"^(e\s*\^\s*\(?[+−-]?\d+\)?|[+−-]?\d+(?:[.,]\d+)?(?:\s*/\s*[+−-]?\d+)?)(?=\s|$|[.!;,])", re.I)
SPOKEN_FRACTIONS = {
    "половине": "1/2", "половина": "1/2", "одной второй": "1/2",
    "трети": "1/3", "треть": "1/3", "одной трети": "1/3",
    "четверти": "1/4", "четверть": "1/4", "одной четвертой": "1/4",
    "одной шестой": "1/6",
}
RADICAL_LIMIT = re.compile(
    r"(?:(?:вычисли|найди)предел)?"
    r"\(sqrt\((\d+)([+-])(?:(\d+)\*?)?x\)-(\d+)\)/(?:x|\((\d+)\*?x\))приx(?:→|->)0"
    r"(?:без(?:использования)?правилалопиталя)?"
    r"(?:\.обоснуй(?:ответ|преобразованияирезультат|предельныйпереход))?\.?"
)


def _numeric_conclusion(text: str) -> str | None:
    markers = list(FINAL_MARKER.finditer(text))
    if not markers:
        return None
    suffix = text[markers[-1].start(1):]
    result = EXPLICIT_RESULT.match(suffix)
    if result:
        value, rest = canonical_result(result.group(1)), suffix[result.end():]
    else:
        phrase = re.match(
            r"(?:" + "|".join(SPOKEN_FRACTIONS) + r")(?=\s|$|[.!;,])",
            suffix.lower().replace("ё", "е"),
        )
        if not phrase:
            return None
        value, rest = SPOKEN_FRACTIONS[phrase[0]], suffix[phrase.end():]
    tail = rest.lstrip()
    if tail and not re.match(r"(?:[.!;,]|по\s|поскольку\b|так как\b|из\s|при\s)", tail, re.I):
        return None
    return value


def radical_result_mismatch(task: str, text: str) -> bool:
    """Veto a contradictory explicit result for a recognized radical limit."""
    compact = re.sub(r"\s+", "", task.lower().replace("√", "sqrt").replace("−", "-"))
    form = RADICAL_LIMIT.fullmatch(compact)
    stated = _numeric_conclusion(text)
    if not form or stated is None:
        return False
    square, sign, slope, root, scale = form.groups()
    center, denominator = int(root), int(scale or 1)
    if center <= 0 or int(square) != center * center or denominator <= 0:
        return False
    # Rationalization gives slope / (scale * (sqrt(square+slope*x)+center)).
    numerator = int(slope or 1) * (-1 if sign == "-" else 1)
    return stated != str(Fraction(numerator, 2 * center * denominator))


def _grade_generated(client, exercise: Exercise, text: str, format: str) -> str:
    context = {
        "task": exercise.task, "answer": exercise.answer, "criteria": exercise.criteria, "student": text,
    }
    if format == "short":
        context["format"] = format
    verdict = client.complete_json(prompts.GRADE_COURSE, context)
    status = verdict.get("status") if set(verdict) == {"status"} else None
    if not isinstance(status, str) or status not in {"verified", "insufficient_reasoning", "incorrect", "not_submission"}:
        raise ProviderFormatError("Некорректный вердикт проверочной. Попробуйте повторить отправку.")
    if status == "verified":
        # The grading verdict sees the reference. Confirm positive credit in
        # a separate role with only the task and the learner's own submission.
        verdict = client.complete_json(prompts.VERIFY_COMPLETION, {
            "task": exercise.task, "student_history": [text], "tutor_history": [],
            "mode": "assessment_short" if format == "short" else "assessment",
        })
        if set(verdict) != {"confirmed"} or type(verdict["confirmed"]) is not bool:
            raise ProviderFormatError("Некорректный вердикт экзаменатора")
        if not verdict["confirmed"]:
            return "unconfirmed"
    return "incorrect" if format == "short" and status == "insufficient_reasoning" else status


def grade_submission(client, exercise: Exercise, text: str, *, format="explained") -> str:
    """Return a private status. Format/transport errors leave the submission retryable."""
    if exercise.generated:
        return _grade_generated(client, exercise, text, format)
    bare = canonical_result(text.rstrip(".!?"))
    explicit = bare or _numeric_conclusion(text)
    if explicit is not None and explicit != exercise.answer:
        return "incorrect"
    if bare is not None:
        return "insufficient_reasoning"

    try:
        assessment = Assessment.parse(client.complete_json(prompts.ASSESS, {
            "task": exercise.task,
            "student": text,
            "last_question": "Вычисли предел самостоятельно и обоснуй ответ.",
            "history": [],
            "difficulty": exercise.difficulty,
            "mode": "assessment",
        }))
    except ValueError:
        raise ProviderFormatError("Некорректный формат оценки проверочной") from None
    if assessment.quality == "off_topic":
        return "not_submission"
    if assessment.quality == "incorrect":
        return "incorrect"
    if not assessment.should_verify(text, [text]):
        return "insufficient_reasoning"
    # The exact checker covers canonical literals. Equivalent forms and the
    # reasoning are independently reviewed by the existing examiner.
    verdict = client.complete_json(prompts.VERIFY_COMPLETION, {
        "task": exercise.task, "student_history": [text], "tutor_history": [],
        "mode": "assessment",
    })
    if set(verdict) != {"confirmed"} or type(verdict["confirmed"]) is not bool:
        raise ProviderFormatError("Некорректный вердикт экзаменатора")
    return "verified" if verdict["confirmed"] else "insufficient_reasoning"
