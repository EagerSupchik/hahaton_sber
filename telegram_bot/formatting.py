"""Render practice problems as Telegram Markdown with LaTeX equations."""

from app.scenarios import SCENARIOS
from telegram_bot.generation import LIMIT_INSTRUCTION, find_exercise


LIMITS = {
    "limit-radical": (r"\lim_{x\to 0}\frac{\sqrt{1+x}-1}{x}", "0", "(√(1 + x) − 1) / x"),
    "limit-polynomial": (r"\lim_{x\to 3}\frac{x^2-9}{x-3}", "3", "(x² − 9) / (x − 3)"),
}
_MARKDOWN_ESCAPES = str.maketrans({character: "\\" + character for character in r"\_*[]()~`><#+-=|{}.!$&"})


def _math_message(instruction: str, formula: str, latex: str, question: str) -> tuple[str, str]:
    question = question.translate(_MARKDOWN_ESCAPES)
    compact = (
        f"{instruction.translate(_MARKDOWN_ESCAPES)}\n\n"
        f"*{formula.translate(_MARKDOWN_ESCAPES)}*\n\n{question}"
    )
    return compact, f"{instruction}\n\n$${latex}$$\n\n{question}"


def telegram_markdown(text: str) -> tuple[str, str | None]:
    """Return MarkdownV2 plus rich Markdown with math for recognized problems."""
    task, separator, question = text.partition("\n\n")
    if separator:
        exercise = find_exercise(task)
        if exercise:
            return _math_message(exercise.instruction, exercise.formula, exercise.latex, question)
        for scenario in SCENARIOS:
            formula = LIMITS.get(scenario["id"])
            if task == scenario["task"] and formula:
                latex, point, fraction = formula
                return _math_message(LIMIT_INSTRUCTION, f"lim при x → {point}: {fraction}", latex, question)
    return text.translate(_MARKDOWN_ESCAPES), None
