"""Readiness evidence and configurable criteria for a limits assessment."""

import re
from collections import Counter
from dataclasses import dataclass

from app.learning_plan import PLAN_CATALOG, make_plan
from app.models import Session
from app.pedagogy import normalized


TOPICS = {key: key for key in PLAN_CATALOG if key != "unclassified"}


def task_key(task: str) -> str:
    """Canonicalize supported x-based exercises across spelling and typography."""
    text = normalized(task.translate(str.maketrans({"²": "^2", "³": "^3", "⁴": "^4"})))
    text = text.replace("−", "-").replace("√", "sqrt").replace("tan(", "tg(").replace("**", "^")
    text = re.sub(r"([a-z])\s*(?:→|->|стремится\s+к)\s*(-?\d+)", r"\1→\2", text)
    approached = re.search(r"\b([a-z])→", text)
    if approached and approached[1] != "x":
        text = re.sub(rf"(?<![a-z]){approached[1]}(?![a-z])", "x", text)
    expression = re.findall(r"[a-z0-9()+*/^→.\s-]+", text)
    return "|".join("".join(part.split()).strip(".") for part in expression if any(c.isalnum() for c in part))


ERROR_PATTERNS = {
    "forbidden_method": r"лопитал|дифференцировани",
    "unsafe_cancellation": r"сокращ|общ.{0,10}множител",
    "point_value_vs_limit": r"неопредел|подстанов|0/0",
    "radical": r"корен|корн|сопряж",
    "trig_scaling": r"аргумент|коэффициент|нормиров",
    "power": r"показател|основани|логариф",
}


def error_codes(text: str) -> tuple[str, ...]:
    return tuple(code for code, pattern in ERROR_PATTERNS.items() if re.search(pattern, normalized(text)))


@dataclass(frozen=True)
class ExerciseEvidence:
    session_id: str
    version: int
    task_key: str
    topic: str
    verified: bool
    hint_count: int | None
    errors: tuple[str, ...]
    mode: str = "learning"
    occurred_at: str = ""

    @classmethod
    def from_session(cls, session: Session) -> "ExerciseEvidence":
        return cls(
            session_id=session.id, version=session.version,
            task_key=task_key(session.task),
            topic=(session.learning_plan or make_plan(session.task))["topic"],
            verified=session.status == "completed",
            hint_count=session.hint_count,
            errors=tuple(code for note in session.mistakes for code in error_codes(note)),
            occurred_at=session.messages[-1].created_at if session.messages else session.created_at,
        )


@dataclass(frozen=True)
class MasteryPolicy:
    minimum_exercises: int = 3
    minimum_unassisted: int = 2
    minimum_topics: int = 2
    minimum_transfer: int = 1
    recurring_error_threshold: int = 2
    maximum_unresolved_errors: int = 0

    def __post_init__(self):
        values = (
            self.minimum_exercises, self.minimum_unassisted, self.minimum_topics,
            self.minimum_transfer, self.recurring_error_threshold, self.maximum_unresolved_errors,
        )
        if any(type(value) is not int or value < 0 for value in values) or (
            self.minimum_exercises < 1 or not 1 <= self.minimum_topics <= len(TOPICS)
            or self.recurring_error_threshold < 2
        ):
            raise ValueError("Некорректные пороги готовности")


def assess_mastery(evidence: list[ExerciseEvidence], policy: MasteryPolicy) -> dict:
    distinct, unassisted = set(), set()
    studied = set()
    seen_by_topic = {topic: set() for topic in TOPICS}
    recurring = Counter()
    transfer = 0
    for item in sorted(evidence, key=lambda evidence: evidence.occurred_at):
        if item.mode != "learning" or item.topic not in TOPICS or not item.task_key:
            continue
        recurring.update((item.topic, err) for err in item.errors)
        if not item.verified:
            continue
        key = (item.topic, item.task_key)
        distinct.add(key)
        studied.add(item.topic)
        prior = seen_by_topic[item.topic]
        if item.hint_count == 0 and key not in unassisted:
            if prior - {item.task_key} and item.task_key not in prior:
                transfer += 1
                # Only a later clean solution in a distinct variant clears the accumulated error.
                for err in ERROR_PATTERNS:
                    if err not in item.errors:
                        recurring.pop((item.topic, err), None)
            unassisted.add(key)
        prior.add(item.task_key)
    unresolved = sorted({topic for (topic, _), n in recurring.items() if n >= policy.recurring_error_threshold})
    gates = {
        "completed_exercises": (len(distinct), policy.minimum_exercises),
        "unassisted_exercises": (len(unassisted), policy.minimum_unassisted),
        "studied_topics": (len(studied), policy.minimum_topics),
        "transfer_exercises": (transfer, policy.minimum_transfer),
    }
    reasons = [name for name, (actual, required) in gates.items() if actual < required]
    if len(unresolved) > policy.maximum_unresolved_errors:
        reasons.append("recurring_errors")
    return {
        "assessment_available": not reasons,
        "completed_exercises": len(distinct),
        "unassisted_exercises": len(unassisted),
        "transfer_exercises": transfer,
        "studied_topics": sorted(studied),
        "weak_topics": unresolved,
        "reasons": reasons,
    }
