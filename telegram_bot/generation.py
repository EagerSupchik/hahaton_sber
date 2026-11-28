"""Build practice problems from parameterized mathematical expressions."""

from dataclasses import dataclass
from itertools import product
from random import choice

from app.pedagogy import normalized


@dataclass(frozen=True)
class Exercise:
    guide: str
    instruction: str
    formula: str
    latex: str

    @property
    def statement(self) -> str:
        return f"{self.instruction}\n{self.formula}"


LIMIT_INSTRUCTION = "Вычисли предел без правила Лопиталя и обоснуй ответ."


def _polynomial_limit(point: int) -> Exercise:
    square = point ** 2
    return Exercise(
        "limit-polynomial", LIMIT_INSTRUCTION,
        f"lim при x → {point}: (x² − {square}) / (x − {point})",
        rf"\lim_{{x\to {point}}}\frac{{x^2-{square}}}{{x-{point}}}",
    )


def _radical_limit(factor: int) -> Exercise:
    return Exercise(
        "limit-radical", LIMIT_INSTRUCTION,
        f"lim при x → 0: (√(1 + {factor}x) − 1) / x",
        rf"\lim_{{x\to 0}}\frac{{\sqrt{{1+{factor}x}}-1}}{{x}}",
    )


def _derivative(a: int, b: int, c: int) -> Exercise:
    return Exercise(
        "derivative-polynomial", "Найди производную функции и объясни, какие правила применяешь.",
        f"f(x) = {a}x³ − {b}x² + {c}x", f"f(x)={a}x^3-{b}x^2+{c}x",
    )


def _integral(a: int, b: int, c: int) -> Exercise:
    return Exercise(
        "integral-polynomial", "Найди неопределённый интеграл и обоснуй свой ход.",
        f"∫ ({a}x² − {b}x + {c}) dx", rf"\int ({a}x^2-{b}x+{c})\,dx",
    )


_BY_TOPIC = {
    "пределы": (
        *(_polynomial_limit(point) for point in (2, 4, 5, 6, 7, 8, 9)),
        *(_radical_limit(factor) for factor in range(2, 10)),
    ),
    "производные": tuple(_derivative(*coefficients) for coefficients in product(range(2, 7), repeat=3)),
    "интегралы": tuple(_integral(*coefficients) for coefficients in product(range(2, 7), repeat=3)),
}
TOPICS = tuple(_BY_TOPIC)
_ALIASES = {"предел": "пределы", "производная": "производные", "интеграл": "интегралы"}
_BY_STATEMENT = {
    exercise.statement: exercise for exercises in _BY_TOPIC.values() for exercise in exercises
}


def find_exercise(statement: str) -> Exercise | None:
    return _BY_STATEMENT.get(statement)


def generate_exercise(topic: str = "", previous: str = "") -> Exercise:
    key = normalized(topic) or choice(TOPICS)
    exercises = _BY_TOPIC.get(_ALIASES.get(key, key))
    if exercises is None:
        raise ValueError("Доступны " + ", ".join(TOPICS) + ". Например, отправь /generate пределы.")
    return choice([exercise for exercise in exercises if exercise.statement != previous])
