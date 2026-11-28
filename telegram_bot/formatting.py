"""Render practice problems as Telegram Markdown with LaTeX equations."""

import re

from app.scenarios import SCENARIOS
from telegram_bot.generation import LIMIT_INSTRUCTION, find_exercise
from telegram_bot.topics import EXAMPLE_HEADING, EXPLANATION_HEADING, PRACTICE_HEADING


LIMITS = {
    "limit-radical": (r"\lim_{x\to 0}\frac{\sqrt{1+x}-1}{x}", "0", "(√(1 + x) − 1) / x"),
    "limit-polynomial": (r"\lim_{x\to 3}\frac{x^2-9}{x-3}", "3", "(x² − 9) / (x − 3)"),
}
_MARKDOWN_ESCAPES = str.maketrans({character: "\\" + character for character in r"\_*[]()~`><#+-=|{}.!$&"})
_MATRIX = re.compile(r"\\*begin\s*\{((?:[pbBvV]?matrix|array))\}(?:\{[lcr|]+\})?"
                     r"(.*?)\\*end\s*\{\1\}", re.DOTALL)
_TEXT_MATRIX = re.compile(r"\[\s*(\[[^\[\]\n]+\](?:\s*,\s*\[[^\[\]\n]+\])+)\s*\]")
_MATH_COMMAND = re.compile(r"\\([A-Za-z]+)")
_SYMBOLS = {"cdot": "·", "times": "×", "div": "÷", "to": "→", "infty": "∞", "sum": "∑",
            "int": "∫", "leq": "≤", "geq": "≥", "neq": "≠", "pm": "±", "alpha": "α", "beta": "β",
            "lambda": "λ", "omega": "ω", "pi": "π", "ldots": "…", "dots": "…", "ldotp": ".",
            "left": "", "right": "", "quad": "  ", "qquad": "    "}
_SUPER = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")
_SUB = str.maketrans("0123456789+-", "₀₁₂₃₄₅₆₇₈₉₊₋")
_EXPLANATION_TOKENS = re.compile(
    r"\$\$(?P<block>.*?)\$\$|\\\[(?P<display>.*?)\\\]"
    r"|\$(?P<inline>[^$\n]+)\$|\\\((?P<parenthesized>.*?)\\\)"
    r"|\*\*(?P<bold>[^*\n]+)\*\*", re.DOTALL,
)
# Incorrect JSON escaping can turn the opening characters of a LaTeX command into a control character.
_BROKEN_TEX = re.compile(r"\x0crac|\x09imes|\x09o(?![A-Za-z])|\x0dight|\x0ceft|\x08egin")
_TEX_REPAIRS = {"\frac": r"\frac", "\times": r"\times", "\to": r"\to", "\right": r"\right",
                "\feft": r"\left", "\begin": r"\begin"}
_BARE_TEX = re.compile(r"(?<![A-Za-z\\])(?:frac|rac|times|imes|sum|lim|sqrt|infty|left|right)(?![A-Za-z])")
_TEX_FRACTION = re.compile(r"\\(?:d?frac|tfrac)\s*")


def _argument(text, start):
    if start >= len(text) or text[start] != "{":
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if not depth:
                return text[start + 1:i], i + 1
    return None


def _flatten_fractions(text):
    parts = []
    end = 0
    while match := _TEX_FRACTION.search(text, end):
        top = _argument(text, match.end())
        bottom = None
        if top:
            rest = text[top[1]:]
            bottom = _argument(text, len(text) - len(rest.lstrip()))
        parts.append(text[end:match.start()])
        if not bottom:
            parts.append(match[0])
            end = match.end()
            continue
        parts.append(f"({_flatten_fractions(top[0])})/({_flatten_fractions(bottom[0])})")
        end = bottom[1]
    parts.append(text[end:])
    return "".join(parts)


def _plain_math(text: str) -> str:
    text = re.sub(r"\\(?:\(|\)|\[|\])|\$+", "", text)
    text = _flatten_fractions(text)
    text = re.sub(r"\\sqrt\{([^{}]+)\}", r"√(\1)", text)
    text = re.sub(r"\\(?:text|mathrm|operatorname)\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"([_^])(?:\{([+\-\d]+)\}|([+\-\d]))", lambda m: (m[2] or m[3]).translate(
        _SUPER if m[1] == "^" else _SUB), text)
    text = _MATH_COMMAND.sub(lambda match: _SYMBOLS.get(match[1], match[1]), text)
    return re.sub(r"\\([,;! :&%{}])", r"\1", text).replace("{", "(").replace("}", ")")


def _matrix_rows(match):
    body = match[2].replace(r"\&", "&")
    return tuple(tuple(_plain_math(cell).strip().replace("-", "−") for cell in row.split("&"))
                 for row in re.split(r"\\{2,}", body) if row.strip())


def _render_matrix(match):
    return _render_rows(_matrix_rows(match), match[1])


def _render_rows(rows, kind):
    if not rows:
        return ""
    if len(rows) == 1:
        return "[ " + "   ".join(rows[0]) + " ]"
    left, right = ("⎛⎜⎝", "⎞⎟⎠") if kind == "pmatrix" else ("⎡⎢⎣", "⎤⎥⎦")
    if kind in {"vmatrix", "Vmatrix"}:
        left = right = ("│" if kind == "vmatrix" else "║") * 3
    lines = []
    for i, row in enumerate(rows):
        position = 0 if i == 0 else 2 if i == len(rows) - 1 else 1
        lines.append(f"{left[position]} {'   '.join(row)} {right[position]}")
    return "\n".join(lines)


def _render_text_matrix(match):
    rows = [tuple(cell.strip().replace("-", "−") for cell in row.split(","))
            for row in re.findall(r"\[([^\[\]]+)\]", match[1])]
    return "\n" + _render_rows(rows, "bmatrix")


def _render_matrices(text):
    parts = []
    end = 0
    for matrix in _MATRIX.finditer(text):
        prefix = _plain_math(text[end:matrix.start()]).rstrip()
        parts.append((prefix + "\n" if prefix else "") + _render_matrix(matrix))
        end = matrix.end()
    suffix = _plain_math(text[end:]).strip()
    if suffix:
        parts.append(suffix)
    return "\n".join(parts)


def _generated_math(heading, instruction, formula, question):
    if "\\" not in formula and not _MATRIX.search(instruction):
        rendered = _TEXT_MATRIX.sub(_render_text_matrix, formula).replace(" \n", "\n").strip()
        compact = [part.translate(_MARKDOWN_ESCAPES) for part in (heading, instruction, rendered, question)]
        compact[2] = f"*{compact[2]}*"
        return "\n\n".join(compact), None
    instruction_matrices = {_matrix_rows(matrix) for matrix in _MATRIX.finditer(instruction)}
    formula_matrices = list(_MATRIX.finditer(formula))
    if instruction_matrices or formula_matrices or re.search(r"(?:begin|end)\s*\{\w*matrix\}", formula):
        label = re.match(r"\s*([A-Za-z]\s*=)", formula)
        duplicate = (formula_matrices and all(_matrix_rows(matrix) in instruction_matrices for matrix in formula_matrices)
                     and (not label or label[1].replace(" ", "") in instruction.replace(" ", "")))
        # Some older model replies include the full matrix in the wording, with a bare label in the formula field.
        repeated_label = instruction_matrices and re.fullmatch(r"\s*[A-Za-z]\s*[=:]?\s*", formula)
        if duplicate or repeated_label or (instruction_matrices and not formula_matrices and "matrix}" in formula):
            formula = ""
        rendered = "\n\n".join(_render_matrices(part) for part in (heading, instruction, formula, question) if part)
        return rendered.translate(_MARKDOWN_ESCAPES), None
    instruction = _plain_math(instruction)
    compact, rich = _math_message(f"{heading}\n\n{instruction}", _plain_math(formula), formula, _plain_math(question))
    if re.search(r"[А-Яа-яЁё]|\\(?:begin|end)\b", formula) or formula.count("{") != formula.count("}"):
        rich = None
    return compact, rich


def _math_message(instruction: str, formula: str, latex: str, question: str) -> tuple[str, str]:
    question = question.translate(_MARKDOWN_ESCAPES)
    compact = (
        f"{instruction.translate(_MARKDOWN_ESCAPES)}\n\n"
        f"*{formula.translate(_MARKDOWN_ESCAPES)}*\n\n{question}"
    )
    return compact, f"{instruction.translate(_MARKDOWN_ESCAPES)}\n\n$${latex}$$\n\n{question}"


def _explanation_markdown(heading, body):
    body = _BROKEN_TEX.sub(lambda match: _TEX_REPAIRS[match[0]], body)
    body = re.sub(r"(?<!\$)\$[ \t]*\r?\n[ \t]*\$(?!\$)", "$$", body)
    body = re.sub(r"(?m)^[ \t]*(?:```[^\n]*|#{1,6}[ \t]+)", "", body)
    compact = [f"*{heading}*\n\n"]
    rich = [f"**{heading}**\n\n"]

    def prose(fragment):
        fragment = fragment.replace("**", "").replace("`", "")
        plain = _render_matrices(fragment) if _MATRIX.search(fragment) else _plain_math(fragment)
        escaped = plain.translate(_MARKDOWN_ESCAPES)
        compact.append(escaped)
        rich.append(escaped)

    offset = 0
    has_formatting = False
    for match in _EXPLANATION_TOKENS.finditer(body):
        prose(body[offset:match.start()])
        offset = match.end()
        value = match[match.lastgroup].strip()
        if not value:
            continue
        if match.lastgroup == "bold":
            value = _plain_math(value).translate(_MARKDOWN_ESCAPES)
            compact.append(f"*{value}*")
            rich.append(f"**{value}**")
            has_formatting = True
            continue

        latex = " ".join(value.split())
        latex = _BARE_TEX.sub(lambda token: "\\" + {"rac": "frac", "imes": "times"}.get(token[0], token[0]), latex)
        plain = _render_matrices(latex) if _MATRIX.search(latex) else _plain_math(latex)
        fallback = plain.translate(_MARKDOWN_ESCAPES)
        block = match.lastgroup in {"block", "display"}
        compact.append(f"\n\n{fallback}\n\n" if block else fallback)
        if re.search(r"[\$`<>]|\\(?:begin|end)\b", latex) or latex.count("{") != latex.count("}"):
            rich.append(fallback)
        elif block:
            rich.append(f"\n\n$${latex}$$\n\n")
            has_formatting = True
        else:
            rich.append(f"${latex}$")
            has_formatting = True
    prose(body[offset:])
    return re.sub(r"\n{3,}", "\n\n", "".join(compact)), re.sub(r"\n{3,}", "\n\n", "".join(rich)) if has_formatting else None


def telegram_markdown(text: str) -> tuple[str, str | None]:
    """Return MarkdownV2 plus rich Markdown with math for recognized problems."""
    task, separator, question = text.partition("\n\n")
    if separator:
        if task == EXPLANATION_HEADING:
            return _explanation_markdown(task, question)
        if task == EXAMPLE_HEADING or task.startswith(PRACTICE_HEADING + " "):
            body, separator, tail = question.partition("\n\n")
            instruction, newline, latex = body.rpartition("\n")
            if separator and newline and latex and not any(char in latex for char in "$<>`\r"):
                return _generated_math(task, instruction, latex, tail)
        exercise = find_exercise(task)
        if exercise:
            return _math_message(exercise.instruction, exercise.formula, exercise.latex, question)
        for scenario in SCENARIOS:
            formula = LIMITS.get(scenario["id"])
            if task == scenario["task"] and formula:
                latex, point, fraction = formula
                return _math_message(LIMIT_INSTRUCTION, f"lim при x → {point}: {fraction}", latex, question)
    if _MATRIX.search(text):
        text = _render_matrices(text)
    return text.translate(_MARKDOWN_ESCAPES), None
