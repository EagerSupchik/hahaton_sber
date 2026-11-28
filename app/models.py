"""Shared contract: public DTOs deliberately exclude private model evaluations."""

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Literal


FINAL_CONCLUSION = re.compile(r"\b(?:предел\s+(?:равен|составляет)|ответ\s*[:=])\s*\S", re.I)
REASONING_CUE = re.compile(r"\b(?:по\s+(?:определени|теорем|свойств|первому|второму)|поскольку|так как|"
                           r"сокращ|разлож|домнож|нормиров|непрерыв)", re.I)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Message:
    role: Literal["user", "assistant"]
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

    def public(self) -> dict:
        return {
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
        exact_latest = bool(self.conclusion_quote.strip()) and self.conclusion_quote in text
        explicit_latest = FINAL_CONCLUSION.search(text)
        return (
            self.quality == "correct" and self.reasoning_valid
            and (exact_latest or explicit_latest is not None)
            and len(self.reasoning_quote.strip()) >= 8
            and any(self.reasoning_quote in message for message in student_history)
        )

    def should_verify(self, text: str, student_history: list[str]) -> bool:
        if self.cites_student(text, student_history):
            return True
        conclusion = FINAL_CONCLUSION.search(text)
        quoted_proof = (
            bool(self.conclusion_quote.strip()) and self.conclusion_quote in text
            and len(self.reasoning_quote.strip()) >= 8 and self.reasoning_quote in text
            and self.reasoning_quote != self.conclusion_quote
        )
        # These are routing cues only. The examiner must still validate the whole proof.
        return (
            self.quality in {"correct", "partial"} and (self.reasoning_valid or quoted_proof)
            and conclusion is not None and conclusion.start() >= 40
            and REASONING_CUE.search(text[:conclusion.start()]) is not None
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

