"""Render practice problems as Telegram Markdown with LaTeX equations."""

import re

from app.scenarios import SCENARIOS
from telegram_bot.generation import LIMIT_INSTRUCTION, find_exercise
from telegram_bot.topics import CORRECT, EXAMPLE_HEADING, INCORRECT, PRACTICE_HEADING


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
_TEX_FRACTION = re.compile(r"\\(?:d?frac|tfrac)\s*")
_TEXT_SUM = re.compile(r"[Σ∑]\s*\[\s*([A-Za-z]\s*=\s*[-−]?\d+)\s*(?:to|до|\.{2,3}|…|→)\s*([-−]?\d+|∞)\s*\]\s*", re.I)
_INDEXED_LIMIT = re.compile(r"\blim\[\s*([A-Za-z]\s*→\s*(?:[-−]?\d+|∞))\s*\]")
_TEXT_INDEX = re.compile(r"([_^])\{([A-Za-z0-9+−-]+)\}")
_TEXT_MATH_SYMBOLS = str.maketrans({"∞": r"\infty ", "∫": r"\int ", "−": "-", "*": r"\cdot ",
                                   "·": r"\cdot ", "×": r"\times ", "→": r"\to ", "≤": r"\leq ", "≥": r"\geq "})
_TEXT_SUPER = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")


def _text_latex(formula):
    """Render unambiguous text formulas without changing the saved exercise."""
    series = _TEXT_SUM.match(formula)
    expression = formula[series.end():] if series else formula
    limit = _INDEXED_LIMIT.search(expression)
    expression = _INDEXED_LIMIT.sub("lim", expression)
    expression = _TEXT_INDEX.sub(r"\1(\2)", expression)
    if not expression or not re.fullmatch(r"[A-Za-z0-9\s()+*/^_=.!,'|∞∫−·×→≤≥⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻-]+", expression):
        return None
    if re.search(r"(?<![A-Za-z])(?!(?:d[A-Za-z]|sin|cos|tan|exp|ln|log|lim)\b)[A-Za-z]{2,}", expression):
        return None
    if expression.count("|") % 2 or "||" in expression:
        return None
    depth = 0
    enclosed = expression.startswith("(")
    for i, symbol in enumerate(expression):
        depth += (symbol == "(") - (symbol == ")")
        if depth < 0:
            return None
        if depth == 0 and i < len(expression) - 1:
            enclosed = False
    if depth:
        return None
    if series and enclosed:
        expression = expression[1:-1].strip()
    expression = re.sub(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+", lambda m: "^{" + m[0].translate(_TEXT_SUPER) + "}", expression)
    expression = re.sub(r"([_^])\(([^()]+)\)", r"\1{\2}", expression)
    expression = re.sub(r"([_^])([+−-]\d+|\d{2,})\b", r"\1{\2}", expression)
    expression = re.sub(r"\b(sin|cos|tan|exp|ln|log)\b", r"\\\1", expression)
    expression = expression.translate(_TEXT_MATH_SYMBOLS)
    if limit:
        limit_index = limit[1].translate(_TEXT_MATH_SYMBOLS).strip()
        expression = re.sub(r"\blim\b", lambda _: rf"\lim_{{{limit_index}}}", expression, count=1)
    if "|" in expression:
        expression = re.sub(r"\|([^|]+)\|", r"\\left|\1\\right|", expression)
    if series:
        lower, upper = series.groups()
        # Only promote a quotient when a single positive power or atom forms the entire denominator.
        if expression.count("/") == 1:
            numerator, denominator = map(str.strip, expression.split("/"))
            product = re.sub(r"\([^()]*\)|\{[^{}]*\}", "x", numerator)
            if (numerator and not re.search(r"[()+\-=]", product)
                    and re.fullmatch(r"(?:[0-9]+(?:[.,][0-9]+)?|[A-Za-z])(?:\^(?:[A-Za-z0-9]|\{[A-Za-z0-9]+\}))?", denominator)):
                expression = rf"\frac{{{numerator}}}{{{denominator}}}"
        return rf"\sum_{{{lower.translate(_TEXT_MATH_SYMBOLS)}}}^{{{upper.translate(_TEXT_MATH_SYMBOLS).strip()}}} {expression}"
    return expression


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
    return "\n" + _render_rows(_text_matrix_rows(match), "bmatrix")


def _text_matrix_rows(match):
    return tuple(tuple(cell.strip().replace("-", "−") for cell in row.split(","))
                 for row in re.findall(r"\[([^\[\]]+)\]", match[1]))


def _matrix_label(text, start):
    label = re.search(r"(?<!\w)([A-Za-z][A-Za-z0-9_]*)\s*=\s*$", text[:start])
    return label[1] if label else None


def _format_instruction_matrices(instruction, formula):
    displayed = {(_matrix_label(formula, match.start()), _text_matrix_rows(match))
                 for match in _TEXT_MATRIX.finditer(formula)}
    for match in reversed(list(_TEXT_MATRIX.finditer(instruction))):
        prefix, suffix = instruction[:match.start()], instruction[match.end():]
        label = _matrix_label(instruction, match.start())
        if label and (label, _text_matrix_rows(match)) in displayed:
            assignment = re.search(rf"(?<!\w){re.escape(label)}\s*=\s*$", prefix)
            preceding = prefix[:assignment.start()].rstrip()
            if not preceding or preceding.endswith((".", "!", "?")):
                if suffix.startswith("."):
                    suffix = suffix[1:]
                instruction = preceding + suffix
            else:
                instruction = prefix[:assignment.start()] + label + suffix
        else:
            instruction = prefix.rstrip() + _render_text_matrix(match) + ("\n" + suffix.lstrip() if suffix else "")
    return instruction.strip()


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
    instruction = _format_instruction_matrices(instruction, formula)
    if "\\" not in formula and not _MATRIX.search(instruction):
        formulas = [part.strip() for part in formula.split(";")]
        math = [_text_latex(part) for part in formulas]
        if all(math):
            compact, rich = _math_message(f"{heading}\n\n{instruction}", "\n".join(formulas),
                                          r"\qquad ".join(math), question)
            return compact, rich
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


def telegram_markdown(text: str) -> tuple[str, str | None]:
    """Return MarkdownV2 plus rich Markdown with math for recognized problems."""
    task, separator, question = text.partition("\n\n")
    if separator:
        if task in {CORRECT, INCORRECT}:
            compact, rich = telegram_markdown(question)
            verdict = task.translate(_MARKDOWN_ESCAPES)
            return f"*{verdict}*\n\n{compact}", f"**{verdict}**\n\n{rich}" if rich is not None else None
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
