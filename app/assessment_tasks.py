"""Parameterised limits with exact, independently checked reference answers."""

import re
from dataclasses import dataclass
from fractions import Fraction
from random import SystemRandom
from uuid import uuid4

from app.mastery import TOPICS, task_key


@dataclass(frozen=True)
class Exercise:
    exercise_id: str
    topic: str
    difficulty: int
    task: str
    answer: str
    criteria: str
    title: str = ""
    generated: bool = False
    options: tuple[str, ...] = ()

    def public(self) -> dict:
        result = {"exercise_id": self.exercise_id, "topic": self.topic,
                  "difficulty": self.difficulty, "task": self.task}
        if self.generated:
            result["title"] = self.title
        if self.options:
            result["options"] = self.options
        return result


def _rational(level, a, b, d):
    power = 2 if level == 1 else 3
    b = 0 if level == 1 else b
    d = 1 if level < 3 else d
    constant = -(a ** power + b * a)
    # Independently verify the generated polynomial and reference by exact synthetic division.
    coefficients = [1] + [0] * (power - 2) + [b, constant]
    quotient = [coefficients[0]]
    for coefficient in coefficients[1:-1]:
        quotient.append(coefficient + quotient[-1] * a)
    if coefficients[-1] + quotient[-1] * a != 0:
        raise ArithmeticError("Invalid polynomial template")
    quotient_at_a = sum(value * a ** degree for degree, value in enumerate(reversed(quotient)))
    reference = Fraction(power * a ** (power - 1) + b, d)
    if reference != Fraction(quotient_at_a, d):
        raise ArithmeticError("Inconsistent rational reference")
    linear = f"+{b}x" if b else ""
    denominator = f"({d}(x−{a}))" if d != 1 else f"(x−{a})"
    return (f"(x^{power}{linear}−{-constant})/{denominator}", a, str(reference),
            "Обосновать факторизацию, сокращение в проколотой окрестности и переход к пределу.")


def _radical(level, a, b, d):
    factor = 1 if level < 3 else d
    answer = Fraction(b, 2 * a * factor)
    # In the rationalized denominator the two positive roots agree at the approach point.
    if (a * answer + a * answer) * factor != b or a <= 0:
        raise ArithmeticError("Inconsistent radical reference")
    denominator = "x" if factor == 1 else f"({factor}x)"
    if level == 2:
        expression = f"({a}−√({a*a}−{b}x))/{denominator}"
    else:
        expression = f"(√({a*a}+{b}x)−{a})/{denominator}"
    return (expression, 0, str(answer),
            "Обосновать область определения около нуля, эквивалентность преобразования и предельный переход.")


def _trigonometric(level, a, b, d):
    denominator = "x" if level == 1 else f"sin({b}x)"
    numerator = "tg" if level == 3 else "sin"
    # Both normalized sine ratios tend to 1 and the extra cosine (for tan) is continuous.
    denominator_scale = 1 if level == 1 else b
    answer = Fraction(a, denominator_scale)
    if answer * denominator_scale != a or denominator_scale == 0:
        raise ArithmeticError("Invalid trigonometric reference")
    return (f"{numerator}({a}x)/{denominator}", 0, str(answer),
            "Обосновать нормировку аргументов и допустимость предельных переходов. Допускается другой корректный метод.")


def _remarkable(level, a, b, d):
    coefficient = a if level != 2 else -a
    numerator = 1 if level == 1 else b
    if level == 3:
        numerator = -numerator
    # With t=coefficient*x, numerator/x is (coefficient*numerator)/t.
    exponent = coefficient * numerator
    if Fraction(exponent, coefficient) != numerator:
        raise ArithmeticError("Inconsistent exponential reference")
    sign = "+" if coefficient > 0 else "−"
    return (f"(1{sign}{abs(coefficient)}x)^({str(numerator).replace('-', '−')}/x)", 0, f"e^{exponent}",
            "Обосновать положительность основания в окрестности и применение второго замечательного предела или логарифма.")


FAMILIES = {
    "rational": _rational, "radical": _radical,
    "trigonometric": _trigonometric, "remarkable": _remarkable,
}


def generate_exercise(topic: str, difficulty: int, excluded: set[str]) -> Exercise:
    if topic not in TOPICS or type(difficulty) is not int or not 1 <= difficulty <= 3:
        raise ValueError("Некорректная подтема или сложность")
    rng = SystemRandom()
    for _ in range(64):
        a, b, d = rng.randint(6, 18), rng.randint(2, 12), rng.randint(2, 6)
        expression, point, answer, criteria = FAMILIES[topic](difficulty, a, b, d)
        task = (f"Вычисли предел {expression} при x→{point} без правила Лопиталя. "
                "Обоснуй предельный переход.")
        if task_key(task) not in excluded:
            return Exercise(str(uuid4()), topic, difficulty, task, answer, criteria)
    raise RuntimeError("Не удалось выбрать новое условие")


def generate_exercises(topics: list[str], excluded: set[str], count: int = 3) -> list[Exercise]:
    if not topics or any(topic not in TOPICS for topic in topics) or type(count) is not int or not 1 <= count <= 9:
        raise ValueError("Нет подходящих изученных подтем или неверное число заданий")
    topics = list(dict.fromkeys(topics))
    used = set(excluded)
    result = []
    for index in range(count):
        exercise = generate_exercise(topics[index % len(topics)], index % 3 + 1, used)
        used.add(task_key(exercise.task))
        result.append(exercise)
    return result


RESULT = re.compile(r"(?:e\s*\^\s*\(?[+-]?\d+\)?|[+-]?\d+(?:[.,]\d+)?(?:\s*/\s*[+-]?\d+)?)", re.I)


def canonical_result(text: str) -> str | None:
    text = text.strip().replace("−", "-").replace(" ", "").replace(",", ".")
    if not RESULT.fullmatch(text):
        return None
    try:
        if text.lower().startswith("e^"):
            exponent = int(text[2:].strip("()"))
            return str(1) if exponent == 0 else f"e^{exponent}"
        return str(Fraction(text))
    except (ValueError, ZeroDivisionError):
        return None
