"""Grade a sealed submission with the existing assessment and completion prompts."""

import re

from app import prompts
from app.assessment_tasks import Exercise, canonical_result
from app.gigachat import ProviderFormatError
from app.models import Assessment


FINAL_MARKER = re.compile(
    r"\b(?:предел\s+(?:равен|составляет)|ответ\s*[:=]|\blim[^=\n]{0,60}=)\s*([^\n.!;]+)",
    re.IGNORECASE,
)
EXPLICIT_RESULT = re.compile(r"^(e\s*\^\s*\(?[+−-]?\d+\)?|[+−-]?\d+(?:[.,]\d+)?(?:\s*/\s*[+−-]?\d+)?)(?=\s|$|[.!;,])", re.I)


def _numeric_conclusion(text: str) -> str | None:
    markers = list(FINAL_MARKER.finditer(text))
    if not markers:
        return None
    suffix = text[markers[-1].start(1):]
    result = EXPLICIT_RESULT.match(suffix)
    if not result:
        return None
    tail = suffix[result.end():].lstrip()
    if tail and not re.match(r"(?:[.!;,]|по\s|поскольку\b|так как\b|из\s|при\s)", tail, re.I):
        return None
    return canonical_result(result.group(1))


def grade_submission(client, exercise: Exercise, text: str) -> str:
    """Return a private status. Format/transport errors leave the submission retryable."""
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
