"""Session orchestration, independently testable with an injected model client."""

import hashlib
import json
import threading
from dataclasses import asdict
from typing import Callable, Protocol
from uuid import uuid4

from app import prompts
from app.assessment_grading import radical_result_mismatch
from app.dialogue_security import clean_context, contains_control, is_extraction_request, is_off_topic, task_for_model
from app.gigachat import ProviderError, ProviderFormatError
from app.learning_plan import make_plan
from app.mastery import ExerciseEvidence
from app.models import Assessment, Message, Session
from app.pedagogy import (
    explanation_structure_rejection, is_generic_question, prepare_question,
    question_focus_key, question_structure_rejection, reply_parts, reply_structure_rejection, safe_fallback,
)
from app.scenarios import SCENARIOS
from app.scaffolding import (
    PREREQUISITE_PAUSE, PROBE_AFTER, answers_prerequisite, asks_for_simplification,
    dialogue_intent, goal_explanation, prerequisite, simpler_question,
)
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
    "leading_result": "Задай открытый вопрос без варианта итогового ответа.",
    "math_error": "Перепроверь математическую предпосылку и задай вопрос без готового утверждения.",
}
EXPLANATION_INTENTS = {"clarify", "purpose", "feedback"}
RETURN_TO_TASK = "Давай вернёмся к нашей задаче."


class TutorService:
    def __init__(self, store: Store, client: ModelClient, *, observe: Callable[[dict], None] | None = None):
        self.store = store
        self.client = client
        self._observe = observe
        # Fixed lock stripes avoid retaining a lock for every historical session.
        self._locks = [threading.Lock() for _ in range(64)]

    def create(self, *, scenario_id: str | None = None, task: str | None = None,
               difficulty: int = 2, workspace: dict | None = None, _session_id: str | None = None,
               opening_question: str = "") -> dict:
        if not opening_question and bool(scenario_id) == bool(task):
            raise ValueError("Укажите либо scenario_id, либо собственную задачу")
        if type(difficulty) is not int or not 1 <= difficulty <= 3:
            raise ValueError("Неверная сложность задания")
        if scenario_id:
            scenario = next((item for item in SCENARIOS if item["id"] == scenario_id), None)
            if scenario is None:
                raise ValueError("Неизвестный сценарий")
            task = scenario["task"]
        if opening_question and workspace is not None and not task and not scenario_id:
            task = ""
        elif not isinstance(task, str) or not 10 <= len(task.strip()) <= 4000:
            raise ValueError("Условие должно содержать от 10 до 4000 символов")
        model_task = task_for_model(task)
        first = opening_question or safe_fallback(model_task, [])
        if workspace and workspace.get("review_key"):
            first = "На каком шаге твоё рассуждение привело к ответу из проверочной?"
        first = self._checked_reply(first, model_task)
        session = Session(id=_session_id or str(uuid4()), task=task.strip(), scenario_id=scenario_id,
                          difficulty=difficulty,
                          messages=[Message("assistant", first)], last_question=first,
                          learning_plan=make_plan(model_task) if model_task else None, hint_count=0,
                          choosing_subtopic=bool(opening_question))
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
            if contains_control(reply) or is_off_topic(reply):
                self._record("structure", "rejected", "policy")
                return None, "policy"
            stage = "audit"
            audit = self.client.complete_json(prompts.AUDIT, {
                "task": context["task"], "student_history": context["history"],
                "student": context["student"], "candidate_reply": reply,
                "dialogue_intent": intent,
                "last_question": context["last_question"], "hint": context["hint"],
                "prior_tutor_replies": context["prior_tutor_replies"],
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
        except ProviderError:
            if stage != "audit":
                raise
            self._record("audit", "invalid", "provider_error")
            return None, "audit_unavailable"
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

    def _audited_reply(self, context: dict) -> str:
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
              study_context: dict | None = None, change_subtopic: bool = False, practice=None) -> dict:
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise ValueError("Сообщение должно содержать от 1 до 4000 символов")
        if not isinstance(request_id, str) or not 8 <= len(request_id) <= 100:
            raise ValueError("Нужен уникальный request_id длиной от 8 до 100 символов")
        if type(expected_version) is not int or expected_version < 0 or type(hint) is not bool or type(change_subtopic) is not bool:
            raise ValueError("Некорректная версия занятия или hint")
        arguments = [text, hint, expected_version]
        if change_subtopic:
            arguments.append(change_subtopic)
        fingerprint = hashlib.sha256(json.dumps(arguments, ensure_ascii=False).encode()).hexdigest()
        with self._locks[hash(session_id) % len(self._locks)]:
            previous = self.store.receipt(session_id, request_id, fingerprint)
            if previous is not None:
                return previous
            session = self.store.get(session_id)
            if session.version != expected_version:
                raise Conflict("Обновите занятие: версия сообщения устарела")
            task = task_for_model(session.task)
            history = self._learning_history(session)
            safe_question = self._approved_question(session, task, history)
            # Apply the guard before folder callbacks. A forged topic change must
            # never open an exercise or record completed work.
            if contains_control(text) or is_extraction_request(text) or is_off_topic(text):
                self._record("reply", "context_return")
                return self._save_reply(session, text, f"{RETURN_TO_TASK} {safe_question}",
                                        task, history, request_id, fingerprint, anchor=safe_question)
            if practice is not None and not hint:
                action = practice(session, text, change_subtopic)
                if action is not None:
                    if action == "clarify":
                        session.choosing_subtopic = True
                        question = "Какую подтему хочешь разобрать дальше?"
                        return self._save_reply(session, text, question, task, history, request_id, fingerprint)
                    task, subtopic, difficulty = action
                    self._change_exercise(session, task, subtopic, difficulty, text)
                    session.version += 1
                    response = session.public()
                    self.store.save_turn(session, expected_version, request_id, fingerprint, response)
                    return response
            if session.status != "active":
                raise Conflict("Занятие завершено; начните новое")
            if session.turn_count >= 100:
                raise Conflict("Достигнут лимит занятия; начните новую сессию")
            if not task:
                self._record("reply", "context_return")
                return self._save_reply(session, text, f"{RETURN_TO_TASK} {safe_question}",
                                        task, history, request_id, fingerprint, anchor=safe_question)
            recent = history[-24:]
            tutor_replies = [message.content for message in history if message.role == "assistant"][-32:]
            recent_questions = [question for reply in tutor_replies[-12:] if (question := reply_parts(reply)[1])]
            intent = dialogue_intent(text)
            wants_explanation = intent in EXPLANATION_INTENTS
            if session.learning_plan is None:
                session.learning_plan = make_plan(task)
            context = {"task": task, "student": text, "last_question": safe_question,
                       "history": [asdict(message) for message in recent], "recent_questions": recent_questions,
                       "prior_tutor_replies": tutor_replies,
                       "task_family": session.learning_plan.get("topic", "unclassified"),
                       "forbidden_methods": session.learning_plan.get("forbidden_methods", []),
                       "mistakes": session.mistakes[-12:], "completed_steps": session.completed_steps[-16:],
                       "difficulty": session.difficulty, "hint": hint and not wants_explanation,
                       "dialogue_intent": intent}
            if study_context:
                context["study_context"] = clean_context(study_context)
            needs_help = hint or intent in {"clarify", "simplify"} or asks_for_simplification(text)
            if session.prerequisite_index is not None or (needs_help and session.stuck_count >= PROBE_AFTER):
                if session.prerequisite_index is not None and wants_explanation:
                    reply = f"Это короткая проверка для исходной задачи. {safe_question}"
                else:
                    reply = self._prerequisite_reply(session, text, needs_help, safe_question)
                return self._save_reply(session, text, reply, task, history, request_id, fingerprint,
                                        anchor=reply_parts(reply)[1] or safe_question)
            if needs_help:
                session.stuck_count += 1
                if session.hint_count is not None:
                    session.hint_count += 1
            if needs_help and (not wants_explanation or (intent == "clarify" and session.stuck_count > 1)):
                session.difficulty = max(1, session.difficulty - 1)
                if not session.scaffold_origin:
                    session.scaffold_origin = safe_question
                question, session.scaffold_depth, goal = simpler_question(
                    session.scaffold_origin, session.scaffold_depth, recent_questions,
                )
                if intent in {"clarify", "simplify"} or session.stuck_count == 2:
                    question = f"{goal_explanation(session.scaffold_origin)} {question}"
                self._record("reply", "scaffold", goal)
            elif wants_explanation:
                if not needs_help and session.hint_count is not None:
                    session.hint_count += 1
                question = self._audited_reply(context)
            else:
                try:
                    assessment = Assessment.parse(self.client.complete_json(prompts.ASSESS, context))
                    self._record("assessment", assessment.quality)
                except (ValueError, ProviderFormatError):
                    self._record("assessment", "invalid", "invalid_format")
                    assessment = Assessment("unclear", "", "", False, False, "", "")
                if assessment.quality == "off_topic" or any(contains_control(value) for value in (
                    assessment.demonstrated_step, assessment.misconception,
                    assessment.reasoning_quote, assessment.conclusion_quote,
                )):
                    self._record("reply", "context_return")
                    return self._save_reply(session, text, f"{RETURN_TO_TASK} {safe_question}",
                                            task, history, request_id, fingerprint, anchor=safe_question)
                if assessment.quality == "correct":
                    session.difficulty = min(3, session.difficulty + 1)
                elif assessment.quality in {"incorrect", "unclear"}:
                    session.difficulty = max(1, session.difficulty - 1)
                progress = (assessment.quality in {"correct", "partial"} and assessment.demonstrated_step
                            and assessment.demonstrated_step not in session.completed_steps)
                if progress:
                    session.completed_steps.append(assessment.demonstrated_step)
                    if session.scaffold_origin:
                        context["scaffold_return_goal"] = session.scaffold_origin
                    self._reset_scaffold(session)
                if assessment.misconception:
                    session.mistakes.append(assessment.misconception)
                student_history = [message.content for message in history if message.role == "user"] + [text]
                # Bind completion to student evidence. An explicit conclusion in the
                # latest message can reach VERIFY even if ASSESS quoted an earlier step.
                eligible = assessment.should_verify(text, student_history)
                if eligible and radical_result_mismatch(task, text):
                    eligible = False
                    self._record("completion", "rejected", "numeric_mismatch")
                confirmed = False
                if eligible:
                    try:
                        verdict = self.client.complete_json(prompts.VERIFY_COMPLETION, {
                            "task": task, "student_history": student_history,
                            "tutor_history": tutor_replies,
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
                    question = self._audited_reply(context)
            return self._save_reply(session, text, question, task, history, request_id, fingerprint)

    @staticmethod
    def _learning_history(session):
        excluded = set(session.non_evidence_turns)
        return [message for index, message in enumerate(session.messages)
                if index not in excluded and index - 1 not in excluded
                and message.role in {"user", "assistant"} and not contains_control(message.content)
                and (message.role != "user" or not (is_extraction_request(message.content) or is_off_topic(message.content)))]

    @staticmethod
    def _approved_question(session, task, history, *, question=None):
        # Use the server's saved anchor. If a legacy session has no suitable
        # approved question, take a local question rather than echo input.
        anchor = question if question is not None else session.last_question
        evidence = " ".join(message.content for message in history if message.role == "user")
        if (not contains_control(anchor) and not is_off_topic(anchor)
                and not question_structure_rejection(anchor, task, evidence)
                and any(message.role == "assistant" and reply_parts(message.content)[1] == anchor
                        for message in session.messages)):
            return anchor
        return safe_fallback(task, [])

    @staticmethod
    def _checked_reply(reply, task, evidence=""):
        if not contains_control(reply) and not is_off_topic(reply) and reply_structure_rejection(reply, task, evidence) is None:
            return reply
        return safe_fallback(task, [])

    def _save_reply(self, session, text, reply, task, history, request_id, fingerprint, *, anchor=None):
        expected_version = session.version
        evidence = " ".join([*(message.content for message in history if message.role == "user"), text])
        reply = self._checked_reply(reply, task, evidence)
        if anchor is not None:
            session.non_evidence_turns.append(len(session.messages))
        else:
            session.turn_count += 1
        session.messages.extend([Message("user", text), Message("assistant", reply)])
        session.last_question = reply_parts(reply)[1] or anchor or session.last_question
        session.version += 1
        response = session.public()
        self.store.save_turn(session, expected_version, request_id, fingerprint, response)
        return response

    @staticmethod
    def _reset_scaffold(session):
        session.scaffold_origin, session.scaffold_depth = "", 0
        session.stuck_count, session.prerequisite_index = 0, None

    def _prerequisite_reply(self, session, text, needs_help, safe_question):
        if not session.scaffold_origin:
            session.scaffold_origin = safe_question
        index = session.prerequisite_index
        if index is None:
            index = 0
        else:
            current = prerequisite(session.learning_plan, session.scaffold_origin, index)
            if current is None:
                current = prerequisite(session.learning_plan, session.scaffold_origin, index - 1)
            if not needs_help and answers_prerequisite(text, current[1]):
                # Validate the old target before reusing it. The result of this
                # small exercise is not evidence for completion of the main task.
                origin = self._approved_question(
                    session, task_for_model(session.task), self._learning_history(session),
                    question=session.scaffold_origin,
                )
                self._reset_scaffold(session)
                self._record("reply", "prerequisite_confirmed")
                return f"Вернёмся к исходному вопросу. {origin}"
            if prerequisite(session.learning_plan, session.scaffold_origin, index) is None:
                return PREREQUISITE_PAUSE
            index += 1
        session.prerequisite_index = index
        session.stuck_count += 1
        if needs_help and session.hint_count is not None:
            session.hint_count += 1
        self._record("reply", "prerequisite")
        item = prerequisite(session.learning_plan, session.scaffold_origin, index)
        return f"Проверим это на отдельном простом примере. {item[0]}" if item else PREREQUISITE_PAUSE

    def _change_exercise(self, session, task, subtopic, difficulty, text):
        if len(session.previous_exercises) >= 40:
            raise Conflict("В этом чате уже 40 заданий. Откройте новый чат по теме.")
        evidence = asdict(ExerciseEvidence.from_session(session)) if session.task else None
        session.previous_exercises.append({
            "task": session.task, "task_after": session.task_after, "subtopic": session.subtopic,
            "messages": [asdict(message) for message in session.messages], "evidence": evidence,
            "mistakes": session.mistakes[-4:], "difficulty": session.difficulty,
        })
        model_task = task_for_model(task)
        first = self._checked_reply(safe_fallback(model_task, []), model_task)
        session.task, session.subtopic, session.difficulty = task, subtopic, difficulty
        session.status, session.turn_count, session.hint_count = "active", 0, 0
        session.learning_plan, session.last_question = make_plan(model_task), first
        session.completed_steps, session.mistakes = [], []
        self._reset_scaffold(session)
        session.non_evidence_turns = []
        session.exercise_number += 1
        session.choosing_subtopic, session.task_after = False, 1
        session.messages = [Message("user", text), Message("assistant", first)]

