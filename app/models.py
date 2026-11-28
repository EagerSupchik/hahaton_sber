"""Shared contract: public DTOs deliberately exclude private model evaluations."""

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Literal


FINAL_RESULT_MARKER = (
    r"\b(?:предел\s+(?:равен|составляет)\s+|предел\s+(?=[+−-]?\d|e\s*\^)"
    r"|ответ\s*[:=]\s*|lim[^=\n]{0,60}=\s*)"
)
FINAL_CONCLUSION = re.compile(FINAL_RESULT_MARKER + r"\S", re.I)
REASONING_CUE = re.compile(r"\b(?:по\s+(?:определени|теорем|свойств|первому|второму)|поскольку|так как|"
                           r"сокращ|разлож|домнож|нормиров|непрерыв)", re.I)
QUOTE_TOKENS = re.compile(r"\d+[.,]\d+\w*|\w+|[^\w\s]")
DOUBLE_QUOTES = str.maketrans('«»“”„‟', '""""""')
TERMINAL_PROSE = {".", ",", ";"}
MATH_BOUNDARY = frozenset("+-−–⁻⁺±∓*/×÷⋅·^=≠≈<>≤≥∈∉∣|!′″’'\\→√∑∫⁰¹²³⁴⁵⁶⁷⁸⁹")


def _quote_tokens(text: str) -> list[str]:
    return QUOTE_TOKENS.findall(text.translate(DOUBLE_QUOTES))


def _citation_tokens(quote: str) -> list[str]:
    excerpt = _quote_tokens(quote)
    if excerpt and excerpt[-1] in TERMINAL_PROSE:
        excerpt.pop()
    if len(excerpt) > 2 and excerpt[0] == excerpt[-1] == '"':
        excerpt = excerpt[1:-1]
        if excerpt[-1] in TERMINAL_PROSE:
            excerpt.pop()
    return excerpt


def _citation_present(quote: str, text: str) -> bool:
    """Match one contiguous excerpt, allowing only spelling-neutral formatting."""
    excerpt = _citation_tokens(quote)
    if not excerpt:
        return False

    source = _quote_tokens(text)
    for start in range(len(source) - len(excerpt) + 1):
        end = start + len(excerpt)
        if source[start:end] != excerpt:
            continue
        before = start - 1
        if before >= 0 and source[before] == '"':
            before -= 1
        if before >= 0 and (source[before] in MATH_BOUNDARY or source[before].casefold() in {"не", "ни", "нет"}):
            continue
        if end < len(source) and source[end] in MATH_BOUNDARY:
            continue
        return True
    return False


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Message:
    role: Literal["user", "assistant", "action", "notice", "guidance"]
    content: str
    created_at: str = field(default_factory=now)


@dataclass
class Session:
    id: str
    task: str
    scenario_id: str | None = None
    status: str = "active"
    difficulty: int = 2
    turn_count: int = 0
    version: int = 0
    messages: list[Message] = field(default_factory=list)
    mistakes: list[str] = field(default_factory=list)
    completed_steps: list[str] = field(default_factory=list)
    request_ids: list[str] = field(default_factory=list)
    last_question: str = ""
    created_at: str = field(default_factory=now)
    learning_plan: dict | None = None
    hint_count: int | None = None
    scaffold_origin: str = ""
    scaffold_depth: int = 0
    # Accept sessions saved by AI-09. Only its evidence exclusions affect the restored tutor.
    stuck_count: int = 0
    prerequisite_index: int | None = None
    non_evidence_turns: list[int] = field(default_factory=list)
    subtopic: str = ""
    previous_exercises: list[dict] = field(default_factory=list)
    exercise_number: int = 0
    choosing_subtopic: bool = False
    task_after: int = 0
    task_display: str = ""
    assessment_request: dict | None = None

    def public(self) -> dict:
        result = {
            "id": self.id,
            "task": self.task,
            "scenario_id": self.scenario_id,
            "status": self.status,
            "difficulty": self.difficulty,
            "turn_count": self.turn_count,
            "version": self.version,
            "completed_steps_count": len(self.completed_steps),
            "messages": [asdict(message) for message in self.messages],
            "created_at": self.created_at,
        }
        if self.task_display:
            result["task_display"] = self.task_display
        if self.previous_exercises or self.choosing_subtopic:
            messages, tasks = [], []
            for exercise in self.previous_exercises:
                if exercise["task"]:
                    tasks.append({"index": len(messages) + exercise["task_after"], "task": exercise.get("task_display") or exercise["task"]})
                messages.extend(exercise["messages"])
            if self.task:
                tasks.append({"index": len(messages) + self.task_after, "task": self.task_display or self.task})
            result.update(messages=messages + result["messages"], tasks=tasks, subtopic=self.subtopic,
                          choosing_subtopic=self.choosing_subtopic)
        return result


@dataclass(frozen=True)
class Assessment:
    quality: str
    misconception: str
    demonstrated_step: str
    is_final: bool
    reasoning_valid: bool
    conclusion_quote: str
    reasoning_quote: str

    def cites_student(self, text: str, student_history: list[str]) -> bool:
        return self._quotes_grounded(student_history) and self._cites_student(text)

    def _quotes_grounded(self, student_history: list[str]) -> bool:
        return all(
            not quote.strip() or any(_citation_present(quote, message) for message in student_history)
            for quote in (self.conclusion_quote, self.reasoning_quote)
        )

    def _cites_student(self, text: str) -> bool:
        explicit_latest = FINAL_CONCLUSION.search(text)
        return (
            self.quality == "correct" and self.reasoning_valid
            and (_citation_present(self.conclusion_quote, text) or explicit_latest is not None)
            and len(self.reasoning_quote.strip()) >= 8
        )

    def should_verify(self, text: str, student_history: list[str]) -> bool:
        conclusion = FINAL_CONCLUSION.search(text)
        worked_conclusion = (
            conclusion is not None and conclusion.start() >= 40
            and REASONING_CUE.search(text[:conclusion.start()]) is not None
        )
        if not self._quotes_grounded(student_history):
            # A copied result and a written derivation may request independent
            # verification even when ASSESS rewrote its reasoning excerpt.
            return (
                self.quality == "correct" and self.reasoning_valid and worked_conclusion
                and FINAL_CONCLUSION.search(self.conclusion_quote) is not None
                and _citation_present(self.conclusion_quote, text)
            )
        if self._cites_student(text):
            return True
        quoted_reasoning = (
            len(self.reasoning_quote.strip()) >= 8 and _citation_present(self.reasoning_quote, text)
            and _citation_tokens(self.reasoning_quote) != _citation_tokens(self.conclusion_quote)
        )
        # These are routing cues only. The examiner must still validate the whole proof.
        return (
            self.quality in {"correct", "partial"} and (self.reasoning_valid or quoted_reasoning)
            and worked_conclusion
        )

    @classmethod
    def parse(cls, data: dict) -> "Assessment":
        fields = {"quality", "misconception", "demonstrated_step", "is_final", "reasoning_valid", "conclusion_quote", "reasoning_quote"}
        if set(data) != fields:
            raise ValueError("Invalid assessment fields")
        if not isinstance(data["quality"], str) or data["quality"] not in {
            "correct", "partial", "incorrect", "unclear", "off_topic"
        }:
            raise ValueError("Invalid assessment quality")
        for key in ("is_final", "reasoning_valid"):
            if type(data[key]) is not bool:
                raise ValueError("Expected boolean")
        for key in fields - {"is_final", "reasoning_valid"}:
            if not isinstance(data[key], str) or len(data[key]) > 600:
                raise ValueError("Invalid assessment text")
        return cls(**data)

