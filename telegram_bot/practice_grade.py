"""Compare numeric matrix answers exactly before asking the model to grade prose."""

import re
from fractions import Fraction


_MATRIX = re.compile(r"\[\s*(\[[^\[\]]+\](?:\s*[,;]?\s*\[[^\[\]]+\])*)\s*\]")
_TEX_MATRIX = re.compile(r"\\begin\{([pbB]?matrix)\}(.*?)\\end\{\1\}", re.DOTALL)
_VALUE = re.compile(r"[+-]?(?:\d+(?:\.\d+)?|\d+\s*/\s*[+-]?\d+)")
_LABEL = re.compile(r"\s*(?:(?:ответ\s*:?\s*|A\s*(?:\^\{?-1\}?|⁻¹)?\s*=\s*))*", re.I)


def _parse(rows):
    if (not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows)
            or any(not _VALUE.fullmatch(value) for row in rows for value in row)):
        return None
    try:
        return tuple(tuple(Fraction(re.sub(r"\s+", "", value)) for value in row) for row in rows)
    except (ValueError, ZeroDivisionError):
        return None


def _matrices(text):
    text = text.replace("−", "-")
    for match in _MATRIX.finditer(text):
        rows = [re.split(r"\s*,\s*|\s+", re.sub(r"\s*/\s*", "/", row.strip()))
                for row in re.findall(r"\[([^\[\]]+)\]", match[1])]
        if (matrix := _parse(rows)) is not None:
            yield match, matrix
    for match in _TEX_MATRIX.finditer(text):
        body = re.sub(r"\\(?:d?frac|tfrac)\{([+-]?\d+)\}\{([+-]?\d+)\}", r"\1/\2", match[2])
        rows = [[cell.strip() for cell in row.split("&")] for row in re.split(r"\\\\", body) if row.strip()]
        if (matrix := _parse(rows)) is not None:
            yield match, matrix


def matrix_verdict(reference, student):
    expected = list(_matrices(reference))
    if len(expected) != 1:
        return None
    match, matrix = expected[0]
    if not _LABEL.fullmatch(reference[:match.start()].strip(" $")) or reference[match.end():].strip(" \n\t.$"):
        return None
    submitted = list(_matrices(student))
    if len(submitted) == 1:
        candidate, values = submitted[0]
        prefix, suffix = student[:candidate.start()].strip(" $"), student[candidate.end():].strip(" \n\t.$")
        if _LABEL.fullmatch(prefix) and not suffix:
            return "verified" if values == matrix else "incorrect"
    if not submitted and re.fullmatch(r"[\w\s.,!?-]+", student) and not re.search(r"\b\d+\b", student):
        return "incorrect"
    return None
