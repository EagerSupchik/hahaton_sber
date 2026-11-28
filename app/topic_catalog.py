"""Extensible topic registry and verified checkpoints for the limits demonstrator."""

import re
from dataclasses import dataclass
from typing import Callable

from app.assessment_tasks import Exercise, generate_exercise
from app.pedagogy import normalized


@dataclass(frozen=True)
class Checkpoint:
    id: str
    question: str
    answer_pattern: str

    def observes(self, response: str) -> bool:
        return re.fullmatch(self.answer_pattern, normalized(response).rstrip(".!?")) is not None


@dataclass(frozen=True)
class Topic:
    id: str
    title: str
    subtopics: tuple[tuple[str, str], ...]
    checkpoints: tuple[Checkpoint, ...]
    generator: Callable[[str, int, set[str]], Exercise] | None = None
    focused: tuple[tuple[str, Checkpoint], ...] = ()


LIMITS = Topic(
    "limits", "Пределы",
    (("rational", "Рациональные функции"), ("radical", "Иррациональные выражения"),
     ("trigonometric", "Тригонометрические пределы"), ("remarkable", "Замечательные пределы со степенью")),
    (
        Checkpoint("substitution", "К какому числу приближается x+3, если x стремится к 2?",
                   r"(?:(?:к|будет|получится|к числу)\s+)?(?:5|пяти|пять)"),
        Checkpoint("domain", "Какое действие в дроби становится невозможным при подстановке, если знаменатель обращается в ноль?",
                   r"(?:(?:потому что\s+)?нельзя\s+(?:делить|разделить)\s+на\s+н[оу]ль|деление на н[оу]ль(?:\s+не определено)?|разделить на н[оу]ль|делить на н[оу]ль)"),
    ),
    generate_exercise,
    (
        ("radical", Checkpoint("root_value", "Какое значение принимает квадратный корень из девяти?",
                               r"(?:3|три|трем)")),
        ("trigonometric", Checkpoint("trig_argument", "К чему стремится аргумент синуса в sin(3x), если x стремится к нулю?",
                                     r"(?:к\s+)?(?:0|нолю|нулю|ноль)")),
        ("remarkable", Checkpoint("power_parts", "Какую часть степени нужно проверить, если её основание стремится к единице?",
                                  r"(?:ее\s+)?показател(?:ь|я|ем)(?:\s+степени)?")),
    ),
)

TOPICS = {
    "limits": LIMITS,
    "derivatives": Topic("derivatives", "Производные", (), ()),
    "integrals": Topic("integrals", "Интегралы", (), ()),
    "differential_equations": Topic("differential_equations", "Дифференциальные уравнения", (), ()),
}


def catalog() -> list[dict]:
    return [{"id": key, "title": topic.title} for key, topic in TOPICS.items() if topic.generator is not None]
