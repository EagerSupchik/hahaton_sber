"""Adapt GigaChat's tutor questions to Telegram and the shared question validator."""

import re

from app import prompts


_MODULES_RATIO = re.compile(r"\|\s*a_(?:\{n\s*\+\s*1\}|\(n\s*\+\s*1\)|n\+1)\s*\|\s*/\s*\|\s*a_(?:\{n\}|n)\s*\|")
_MODULE = re.compile(r"(?P<word>модул\w*\s+(?:(?:общего|текущего|следующего)\s+)?член\w*\s+)?"
                     r"\|\s*a_(?P<index>\{n(?:\s*\+\s*1)?\}|\(n\s*\+\s*1\)|n)\s*\|", re.I)
_IMPERATIVE = re.compile(r"^(запиши|найди|определи|вычисли|обозначь|назови|сравни)\s+", re.I)


def _normalize_question(text):
    text = text.strip()
    text = _MODULES_RATIO.sub("отношение модулей соседних членов", text)

    def module(match):
        if match["word"]:
            return match["word"].rstrip()
        member = "следующего члена ряда" if "+" in match["index"] else "текущего члена ряда"
        return "модуль " + member

    text = _MODULE.sub(module, text)
    verbs = {"запиши": "записать", "найди": "найти", "определи": "определить", "вычисли": "вычислить",
             "обозначь": "обозначить", "назови": "назвать", "сравни": "сравнить"}
    if match := _IMPERATIVE.match(text):
        body = text[match.end():].rstrip(" .?")
        if body and not re.search(r"[.!?;:]|,\s*(?:что|как|чему)\b", body):
            text = f"Как {verbs[match[1].casefold()]} {body}?"
    return re.sub(r"\s+(?=[?,])", "", text)


class TelegramModel:
    def __init__(self, client):
        self.client = client

    def complete_json(self, system, context):
        answer = self.client.complete_json(system, context)
        if system == prompts.GUIDE and set(answer) == {"question"} and isinstance(answer["question"], str):
            return {"question": _normalize_question(answer["question"])}
        return answer
