"""Session orchestration, independently testable with an injected model client."""

import hashlib
import json
import threading
from dataclasses import asdict
from typing import Callable, Protocol
from uuid import uuid4

from app import prompts
from app.assessment_grading import radical_result_mismatch
from app.gigachat import ProviderError, ProviderFormatError
from app.learning_plan import make_plan
from app.models import Assessment, Message, Session
from app.pedagogy import (
    asks_for_answer, explanation_structure_rejection, is_generic_question, prepare_question,
    question_focus_key, question_structure_rejection, reply_parts, safe_fallback,
)
from app.scenarios import SCENARIOS
from app.scaffolding import asks_for_simplification, dialogue_intent, goal_explanation, simpler_question
from app.store import Conflict, Store


class ModelClient(Protocol):
    def complete_json(self, system: str, context: dict) -> dict: ...


AUDIT_REJECTIONS = {"leak", "generic", "repeat", "misaligned", "math_error", "format_or_policy"}
REPAIR_INSTRUCTIONS = {
    "generic": "Назови один конкретный объект или шаг из текущего рассуждения.",
    "repeat": "Выбери другую предпосылку, которую ещё не проверяли.",
    "misaligned": "Привяжи вопрос к смыслу последней реплики и текущей сложности.",
    "question_shape": "Если нужен вопрос, верни один вопрос, который заканчивается знаком вопроса.",
    "notation_not_in_source": "Назови объект словами или процитируй обозначение из условия или шага студента.",
    "number_not_in_source": "Убери новые числа. Спроси об объекте из условия.",
    "multiple_clauses": "В поле question оставь один вопрос. Пояснение помести отдельно.",
    "explanation_shape": "В explanation оставь до трёх коротких повествовательных предложений.",
    "explanation_notation": "Поясни цель словами, без чисел, формул и вычислений.",
    "explanation_step": "Поясни смысл вопроса, не называя вычисленный результат, область определения или следующий метод.",
    "explanation_required": "Кратко ответь на просьбу о пояснении или обратной связи перед вопросом.",
    "leak": "Задай вопрос о более ранней предпосылке без подсказки ответа или преобразования.",
    "math_error": "Перепроверь математическую предпосылку и задай вопрос без готового утверждения.",
}
EXPLANATION_INTENTS = {"clarify", "purpose", "feedback"}


class TutorService:
    def __init__(self, store: Store, client: ModelClient, *, observe: Callable[[dict], None] | None = None):
        self.store = store
        self.client = client
        self._observe = observe
        # Fixed lock stripes avoid retaining a lock for every historical session.
        self._locks = [threading.Lock() for _ in range(64)]

    def create(self, *, scenario_id: str | None = None, task: str | None = None,
               difficulty: int = 2, workspace: dict | None = None, _session_id: str | None = None) -> dict:
        if bool(scenario_id) == bool(task):
            raise ValueError("Укажите либо scenario_id, либо собственную задачу")
        if type(difficulty) is not int or not 1 <= difficulty <= 3:
            raise ValueError("Неверная сложность задания")
        if scenario_id:
            scenario = next((item for item in SCENARIOS if item["id"] == scenario_id), None)
            if scenario is None:
                raise ValueError("Неизвестный сценарий")
            task = scenario["task"]
        if not isinstance(task, str) or not 10 <= len(task.strip()) <= 4000:
            raise ValueError("Условие должно содержать от 10 до 4000 символов")
        first = safe_fallback(task, [])
        session = Session(id=_session_id or str(uuid4()), task=task.strip(), scenario_id=scenario_id,
                          difficulty=difficulty,
                          messages=[Message("assistant", first)], last_question=first,
                          learning_plan=make_plan(task), hint_count=0)
        if workspace is None:
            self.store.create(session)
        else:
            self.store.create(session, workspace)
        return session.public()

    def _record(self, stage: str, outcome: str, reason: str | None = None) -> None:
        if self._observe is not None:
            self._observe({"stage": stage, "outcome": outcome, "reason": reason})

    def _candidate(self, context: dict) -> tuple[str | None, str]:
        stage = "guide"
        try:
            generated = self.client.complete_json(prompts.GUIDE, context)
            if set(generated) not in ({"question"}, {"explanation", "question"}) or any(
                type(value) is not str for value in generated.values()
            ):
                raise ProviderFormatError("Некорректные поля ответа тьютора")
            intent = context["dialogue_intent"]
            explanation = generated.get("explanation", "").strip(" ")
            raw = generated["question"].strip(" ")
            question = prepare_question(raw) if raw else ""
            if question != raw:
                self._record("structure", "normalized", "punctuation")
            if intent == "practice" and explanation and (reason := explanation_structure_rejection(explanation)):
                # The question is still checked and audited as the whole delivered reply.
                self._record("structure", "discarded_explanation", reason)
                explanation = ""
            rejection = self._structure_rejection(explanation, question, context)
            if rejection:
                self._record("structure", "rejected", rejection)
                return None, rejection
            if question and is_generic_question(question):
                self._record("pedagogy", "rejected", "generic")
                return None, "generic"
            focus = question_focus_key(question) if question else None
            explaining_current = intent in {"clarify", "purpose"} and focus == question_focus_key(context["last_question"])
            if focus and not explaining_current and any(
                focus == question_focus_key(previous) for previous in context["recent_questions"]
            ):
                self._record("pedagogy", "rejected", "repeat")
                return None, "repeat"

            reply = " ".join(part for part in (explanation, question) if part)
            stage = "audit"
            audit = self.client.complete_json(prompts.AUDIT, {
                "task": context["task"], "student_history": context["history"],
                "student": context["student"], "candidate_reply": reply,
                "dialogue_intent": intent,
                "last_question": context["last_question"], "hint": context["hint"],
            })
            if set(audit) == {"safe", "reason"} and isinstance(audit["reason"], str):
                if audit["safe"] is True and audit["reason"] == "ok":
                    self._record("audit", "accepted", "ok")
                    return reply, "ok"
                if audit["safe"] is False and audit["reason"] in AUDIT_REJECTIONS:
                    self._record("audit", "rejected", audit["reason"])
                    return None, audit["reason"]
        except ProviderFormatError:
            pass
        self._record(stage, "invalid", "invalid_format")
        return None, "invalid_format"

    @staticmethod
    def _structure_rejection(explanation: str, question: str, context: dict) -> str | None:
        intent = context["dialogue_intent"]
        if explanation:
            if rejection := explanation_structure_rejection(explanation):
                return rejection
        elif intent in EXPLANATION_INTENTS or intent == "check_attempt":
            return "explanation_required"
        if question or intent != "clarify":
            return question_structure_rejection(question, context["task"], context["student"])
        return None

    def _question(self, context: dict) -> str:
        question, reason = self._candidate(context)
        if question is None and reason in REPAIR_INSTRUCTIONS:
            self._record("repair", "attempted", reason)
            repair_context = {**context, "repair_reason": reason, "repair_instruction": REPAIR_INSTRUCTIONS[reason]}
            try:
                question, reason = self._candidate(repair_context)
            except ProviderError:
                self._record("repair", "invalid", "provider_error")
                reason = "repair_provider_error"
        if question is not None:
            self._record("reply", "generated")
            return question
        self._record("reply", "fallback", reason)
        if context["dialogue_intent"] == "clarify":
            return goal_explanation(context["last_question"])
        if context["dialogue_intent"] == "purpose":
            return f'{goal_explanation(context["last_question"], purpose=True)} {context["last_question"]}'
        if context["dialogue_intent"] in {"feedback", "check_attempt"}:
            return ("Для проверки важно связать твой вывод с тем, что ты сделал. "
                    f'{context["last_question"]}')
        return safe_fallback(context["task"], context["recent_questions"], context["student"], hint=context["hint"])

    def reply(self, session_id: str, *, text: str, request_id: str, expected_version: int, hint: bool = False,
              study_context: dict | None = None) -> dict:
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise ValueError("Сообщение должно содержать от 1 до 4000 символов")
        if not isinstance(request_id, str) or not 8 <= len(request_id) <= 100:
            raise ValueError("Нужен уникальный request_id длиной от 8 до 100 символов")
        if type(expected_version) is not int or expected_version < 0 or type(hint) is not bool:
            raise ValueError("Некорректная версия занятия или hint")
        fingerprint = hashlib.sha256(json.dumps([text, hint, expected_version], ensure_ascii=False).encode()).hexdigest()
        with self._locks[hash(session_id) % len(self._locks)]:
            previous = self.store.receipt(session_id, request_id, fingerprint)
            if previous is not None:
                return previous
            session = self.store.get(session_id)
            if session.version != expected_version:
                raise Conflict("Обновите занятие: версия сообщения устарела")
            if session.status != "active":
                raise Conflict("Занятие завершено; начните новое")
            if session.turn_count >= 100:
                raise Conflict("Достигнут лимит занятия; начните новую сессию")
            recent = session.messages[-24:]
            recent_questions = [question for message in recent if message.role == "assistant"
                                if (question := reply_parts(message.content)[1])]
            intent = dialogue_intent(text)
            wants_explanation = intent in EXPLANATION_INTENTS
            if session.learning_plan is None:
                session.learning_plan = make_plan(session.task)
            context = {"task": session.task, "student": text, "last_question": session.last_question,
                       "history": [asdict(message) for message in recent], "recent_questions": recent_questions,
                       "learning_plan": session.learning_plan,
                       "mistakes": session.mistakes[-12:], "completed_steps": session.completed_steps[-16:],
                       "difficulty": session.difficulty, "hint": hint and not wants_explanation,
                       "dialogue_intent": intent}
            if study_context:
                context["study_context"] = study_context
            if asks_for_answer(text):
                self._record("reply", "direct_redirect")
                question = safe_fallback(session.task, recent_questions)
            elif not wants_explanation and (hint or intent == "simplify" or asks_for_simplification(text)):
                if session.hint_count is not None:
                    session.hint_count += 1
                session.difficulty = max(1, session.difficulty - 1)
                if not session.scaffold_origin:
                    session.scaffold_origin = session.last_question
                question, session.scaffold_depth, goal = simpler_question(
                    session.scaffold_origin, session.scaffold_depth, recent_questions,
                )
                if intent == "simplify":
                    question = f"{goal_explanation(session.scaffold_origin)} {question}"
                self._record("reply", "scaffold", goal)
            elif wants_explanation:
                if session.hint_count is not None:
                    session.hint_count += 1
                question = self._question(context)
            else:
                try:
                    assessment = Assessment.parse(self.client.complete_json(prompts.ASSESS, context))
                    self._record("assessment", assessment.quality)
                except (ValueError, ProviderFormatError):
                    self._record("assessment", "invalid", "invalid_format")
                    assessment = Assessment("unclear", "", "", False, False, "", "")
                if assessment.quality == "correct":
                    session.difficulty = min(3, session.difficulty + 1)
                elif assessment.quality in {"incorrect", "unclear"}:
                    session.difficulty = max(1, session.difficulty - 1)
                if assessment.quality in {"correct", "partial"} and assessment.demonstrated_step:
                    if assessment.demonstrated_step not in session.completed_steps:
                        session.completed_steps.append(assessment.demonstrated_step)
                if assessment.misconception:
                    session.mistakes.append(assessment.misconception)
                if session.scaffold_origin and (
                    assessment.quality == "correct"
                    or (assessment.quality == "partial" and assessment.demonstrated_step)
                ):
                    context["scaffold_return_goal"] = session.scaffold_origin
                    session.scaffold_origin = ""
                    session.scaffold_depth = 0
                student_history = [message.content for message in session.messages if message.role == "user"] + [text]
                # Bind completion to student evidence. An explicit conclusion in the
                # latest message can reach VERIFY even if ASSESS quoted an earlier step.
                eligible = assessment.should_verify(text, student_history)
                if eligible and radical_result_mismatch(session.task, text):
                    eligible = False
                    self._record("completion", "rejected", "numeric_mismatch")
                confirmed = False
                if eligible:
                    try:
                        verdict = self.client.complete_json(prompts.VERIFY_COMPLETION, {
                            "task": session.task, "student_history": student_history,
                            "tutor_history": [message.content for message in session.messages if message.role == "assistant"],
                        })
                        confirmed = set(verdict) == {"confirmed"} and verdict["confirmed"] is True
                    except ProviderFormatError:
                        pass
                if confirmed:
                    session.status = "completed"
                    question = "Как бы ты объяснил ход своего решения другому студенту?"
                    self._record("reply", "completed")
                else:
                    context.update(assessment=asdict(assessment), difficulty=session.difficulty)
                    question = self._question(context)
            session.messages.extend([Message("user", text), Message("assistant", question)])
            session.last_question = reply_parts(question)[1] or session.last_question
            session.turn_count += 1
            session.version += 1
            response = session.public()
            # Any provider failure before this point leaves the stored turn unchanged.
            self.store.save_turn(session, expected_version, request_id, fingerprint, response)
            return response

