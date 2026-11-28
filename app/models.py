"""Shared contract: public DTOs deliberately exclude private model evaluations."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Literal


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

    @classmethod
    def parse(cls, data: dict) -> "Assessment":
        fields = {"quality", "misconception", "demonstrated_step", "is_final", "reasoning_valid", "conclusion_quote", "reasoning_quote"}
        if set(data) != fields:
            raise ValueError("Invalid assessment fields")
        if data["quality"] not in {"correct", "partial", "incorrect", "unclear", "off_topic"}:
            raise ValueError("Invalid assessment quality")
        for key in ("is_final", "reasoning_valid"):
            if type(data[key]) is not bool:
                raise ValueError("Expected boolean")
        for key in fields - {"is_final", "reasoning_valid"}:
            if not isinstance(data[key], str) or len(data[key]) > 600:
                raise ValueError("Invalid assessment text")
        return cls(**data)

