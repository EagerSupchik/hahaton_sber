"""Recognize requests for help and keep Telegram tutoring questions varied."""

import re
from dataclasses import dataclass

from app.pedagogy import asks_for_answer, normalized, question_focus_key, safe_fallback
from app.scenarios import SCENARIOS
from app.service import TutorService
from telegram_bot.generation import find_exercise


_CHECK_IN = re.compile(r"(?:эй|ау|алло|привет|ты тут|ты здесь|слышишь меня)")
_ALTERNATE = re.compile(
    r"\b(?:другой вопрос|другим способом|другой подход|по[ -]другому|иначе|еще как|как еще)\b"
)
_SUPPORT = re.compile(
    r"\b(?:(?P<stuck>не знаю|не понимаю|не получается|никакую|никакой|никак|застрял[аи]?)"
    r"|(?P<hint>намекни(?:те)?|подскажи(?:те)?|помоги(?:те)?|подсказк[ауие]|попроще|реши сам))\b"
)
_MATH_STEP = re.compile(
    r"^[+−-]?\d+(?:[.,]\d+)?(?:[,.;:]|$)|[a-zа-я0-9²³)]\s*[=≈]\s*\S"
    r"|\b(?:получается|получилось|выходит)\s+(?:[+−-]?\d+|ноль|единица)\b"
)


def support_request(text: str) -> str | None:
    phrase = normalized(text).strip(" .!?…")
    if _CHECK_IN.fullmatch(phrase):
        return "check-in"
    if len(phrase) > 180 or asks_for_answer(phrase):
        return None
    if _ALTERNATE.search(phrase):
        return "alternate"
    request = _SUPPORT.search(phrase)
    if request and not _MATH_STEP.search(phrase[:request.start()].rstrip()):
        return request.lastgroup
    return None


@dataclass(frozen=True)
class ExerciseGuide:
    steps: tuple[str, ...]
    easiest: str
    alternate: tuple[str, ...]

    def next_question(self, previous: str) -> str | None:
        for path in ((self.easiest, *self.steps), self.alternate):
            for question, following in zip(path, path[1:]):
                if question == previous:
                    return following
        return None


_GUIDES = {
    "limit-radical": ExerciseGuide(
        steps=(
            "Что получится в числителе, если подставить значение, к которому стремится переменная?",
            "Что получится в знаменателе при подстановке того же значения?",
            "Какое тождество связывает произведение суммы и разности с квадратами?",
            "На какое выражение можно умножить числитель, чтобы применить это тождество?",
        ),
        easiest="Начнём с одного места. Какое число стоит под корнем, когда переменная равна нулю?",
        alternate=(
            "Другой подход — посмотреть на дробь как на отношение приращений. Разность значений какой функции ты видишь в числителе?",
            "В какой точке предел этого отношения даёт производную найденной функции?",
            "Как найти производную этой функции в указанной точке?",
        ),
    ),
    "limit-polynomial": ExerciseGuide(
        steps=(
            "Что получится в знаменателе, если заменить переменную числом, к которому она стремится?",
            "Квадраты каких двух выражений вычитаются в числителе?",
            "Как можно разложить разность квадратов на два множителя?",
            "Какой множитель полученного произведения совпадает со знаменателем?",
            "При каком условии можно сократить этот общий множитель?",
        ),
        easiest="Начнём со знаменателя. Какое число в нём вычитается из переменной?",
        alternate=(
            "Другой подход — увидеть в числителе разность значений одной функции. Какая функция даёт эти два квадрата?",
            "В какой точке предел этого отношения даёт производную найденной функции?",
            "Как найти производную этой функции в указанной точке?",
        ),
    ),
    "derivative-polynomial": ExerciseGuide(
        steps=(
            "Как изменится показатель степени у старшего слагаемого после дифференцирования?",
            "Что произойдёт с коэффициентом при дифференцировании старшего слагаемого?",
            "Как объединить производные слагаемых, сохранив их знаки?",
        ),
        easiest="Начнём со старшего слагаемого. Какая степень переменной в нём стоит?",
        alternate=(
            "Можно начать с самого простого слагаемого. Как найти производную линейного слагаемого?",
            "Как применить правило производной степени к двум оставшимся слагаемым?",
        ),
    ),
    "integral-polynomial": ExerciseGuide(
        steps=(
            "Как подбирают степень первообразной для степенного слагаемого?",
            "Что нужно учесть при подборе коэффициента перед этой степенью?",
            "Как проверить найденную первообразную с помощью дифференцирования?",
        ),
        easiest="Начнём с постоянного слагаемого. Какой вид имеет функция, у которой производная постоянна?",
        alternate=(
            "Можно подбирать первообразную для каждого слагаемого отдельно. С какого слагаемого удобнее начать?",
            "Как проверить первообразную выбранного слагаемого?",
        ),
    ),
}
_SCENARIO_IDS = {scenario["task"]: scenario["id"] for scenario in SCENARIOS}
_GENERAL_QUESTIONS = (
    "Что требуется найти или доказать? Можешь переписать только эту часть условия.",
    "Какое из данных условия тебе уже понятно и что оно говорит о задаче?",
    "На каком слове или обозначении ты застрял? Можешь отправить только его.",
    "Какой простой пример можно взять, чтобы разобраться с условием?",
)
_FOLLOW_UP_QUESTIONS = (
    "Как из твоего последнего шага перейти к тому, что требуется найти?",
    "Чем можно обосновать твой последний шаг?",
    "Как можно использовать полученное наблюдение в следующем шаге?",
)
_CLARIFY_QUESTIONS = (
    "Как ты получил свой ответ из условия задачи?",
    "Можешь показать один переход, который привёл тебя к этому ответу?",
    "Как можно проверить твою мысль на одном простом примере?",
)


class TelegramTutorService(TutorService):
    def _question(self, context: dict) -> str:
        hint = context["hint"]
        seen = {
            question_focus_key(question): position
            for position, question in enumerate(context["recent_questions"])
        }
        request = support_request(context["student"]) if hint else None
        task = context["task"]
        exercise = find_exercise(task)
        guide = _GUIDES.get(exercise.guide if exercise else _SCENARIO_IDS.get(task))
        if not hint:
            quality = context.get("assessment", {}).get("quality")
            if guide and quality in {"correct", "partial"}:
                previous = context["history"][-1]["content"]
                following = guide.next_question(previous)
                if following:
                    return following
            question = self._model_question(context, seen)
            if question is not None:
                return question
            candidates = _FOLLOW_UP_QUESTIONS if quality in {"correct", "partial"} else _CLARIFY_QUESTIONS
            return min(candidates, key=lambda candidate: seen.get(question_focus_key(candidate), -1))

        has_attempt = any(
            message["role"] == "user"
            and not support_request(message["content"])
            and not asks_for_answer(message["content"])
            for message in context["history"]
        )
        if not (guide and (request in {"stuck", "alternate"} or not has_attempt)):
            question = self._model_question(context, seen)
            if question is not None:
                return question

        candidates = _GENERAL_QUESTIONS
        if guide:
            if request == "stuck":
                candidates = (guide.easiest, *guide.steps, guide.alternate[0], *candidates)
            elif request == "alternate":
                candidates = (guide.alternate[0], *guide.steps, guide.easiest, *candidates)
            else:
                candidates = (*guide.steps, guide.easiest, guide.alternate[0], *candidates)
        # Prefer a new question, then the one asked least recently.
        return min(candidates, key=lambda candidate: seen.get(question_focus_key(candidate), -1))

    def _model_question(self, context: dict, seen: dict[str, int]) -> str | None:
        question = super()._question(context)
        fallback = safe_fallback(
            context["task"], context["recent_questions"], context["student"], hint=context["hint"],
        )
        if question == fallback or question_focus_key(question) in seen:
            return None
        return question
