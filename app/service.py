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
from app.gigachat import ProviderFormatError
from app.learning_plan import make_plan
from app.mastery import ExerciseEvidence
from app.models import Assessment, Message, Session
from app.pedagogy import (
    explanation_structure_rejection, is_generic_question, prepare_question,
    question_focus_key, question_structure_rejection, reply_parts,
)
from app.scenarios import SCENARIOS
from app.scaffolding import asks_for_simplification, dialogue_intent
from app.store import Conflict, Store


class ModelClient(Protocol):
    def complete_json(self, system: str, context: dict) -> dict: ...


AUDIT_REJECTIONS = {"leak", "generic", "repeat", "misaligned", "math_error", "format_or_policy"}
REPAIR_INSTRUCTIONS = {
    "generic": "Назови один конкретный объект или шаг из текущего рассуждения.",
    "repeat": "Выбери другую предпосылку, которую ещё не проверяли.",
    "misaligned": "Привяжи вопрос к смыслу последней реплики и текущей сложности.",
    "question_shape": "Верни ровно один вопрос, который заканчивается знаком вопроса.",
    "markup_or_code": "Назови математический объект словами. Убери формулы и разметку.",
    "notation_not_in_source": "Назови математический объект словами.",
    "number_not_in_source": "Убери новые числа. Спроси об объекте из условия.",
    "multiple_clauses": "Верни один вопрос без самостоятельного утверждения.",
    "leak": "Задай вопрос о более ранней предпосылке без подсказки ответа или преобразования.",
    "math_error": "Перепроверь математическую предпосылку и задай вопрос без готового утверждения.",
    "explanation_shape": "Напиши пояснение простыми словами отдельными предложениями.",
    "explanation_notation": "Опиши цель словами, без чисел и вычислений.",
    "explanation_step": "Поясни смысл вопроса без готового преобразования или результата.",
    "explanation_required": "Сначала кратко поясни смысл вопроса или дай обратную связь по шагу.",
    "leading_result": "Задай открытый вопрос без варианта итогового ответа.",
}
EXPLANATION_INTENTS = {"clarify", "purpose", "feedback"}
RETURN_TO_TASK = "Давай вернёмся к нашей задаче."
HELP_BEFORE_PREREQUISITE = 3
MAX_PREREQUISITE_QUESTIONS = 3


class TutorService:
    def __init__(self, store: Store, client: ModelClient, *, observe: Callable[[dict], None] | None = None):
        self.store = store
        self.client = client
        self._observe = observe
        # Fixed lock stripes avoid retaining a lock for every historical session.
        self._locks = [threading.Lock() for _ in range(64)]

    def create(self, *, scenario_id: str | None = None, task: str | None = None,
               difficulty: int = 2, workspace: dict | None = None, _session_id: str | None = None,
               choose_subtopic: bool = False) -> dict:
        if not choose_subtopic and bool(scenario_id) == bool(task):
            raise ValueError("Укажите либо scenario_id, либо собственную задачу")
        if type(difficulty) is not int or not 1 <= difficulty <= 3:
            raise ValueError("Неверная сложность задания")
        display = ""
        if scenario_id:
            scenario = next((item for item in SCENARIOS if item["id"] == scenario_id), None)
            if scenario is None:
                raise ValueError("Неизвестный сценарий")
            task = scenario["task"]
            display = scenario.get("task_display", "")
        if choose_subtopic and workspace is not None and not task and not scenario_id:
            task = ""
        elif not isinstance(task, str) or not 10 <= len(task.strip()) <= 4000:
            raise ValueError("Условие должно содержать от 10 до 4000 символов")
        model_task = task_for_model(task)
        session = Session(id=_session_id or str(uuid4()), task=task.strip(), scenario_id=scenario_id,
                          difficulty=difficulty,
                          learning_plan=make_plan(model_task) if model_task else None, hint_count=0,
                          choosing_subtopic=choose_subtopic, task_display=display)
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
                not isinstance(value, str) for value in generated.values()
            ):
                raise ProviderFormatError("Некорректные поля ответа тьютора")
            intent = context["dialogue_intent"]
            explanation = generated.get("explanation", "").strip(" ")
            raw = generated["question"].strip(" ")
            question = prepare_question(raw) if raw else ""
            if question != raw:
                self._record("structure", "normalized", "format")
            review = (context.get("study_context") or {}).get("assessment_submission", "")
            sources = context["student"] + "\n" + review
            rejection = explanation_structure_rejection(explanation) if explanation else None
            if rejection and intent == "practice" and question:
                self._record("structure", "discarded_explanation", rejection)
                explanation, rejection = "", None
            if not rejection and not explanation and intent in EXPLANATION_INTENTS | {"check_attempt", "simplify"}:
                rejection = "explanation_required"
            if not rejection and (question or intent != "clarify"):
                rejection = question_structure_rejection(question, context["task"], sources)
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
                "task": context["task"], "student_history": context["history"], "student": context["student"],
                "candidate_reply": reply, "dialogue_intent": intent, "prior_tutor_replies": context["prior_tutor_replies"],
                "last_question": context["last_question"], "hint": context["hint"],
                "turn_kind": context.get("turn_kind"), "scaffold_origin": context.get("scaffold_origin"),
                "scaffold_depth": context.get("scaffold_depth"), "recent_questions": context["recent_questions"],
                "assessment_submission": review,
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

    def _audited_reply(self, context: dict) -> str:
        question, reason = self._candidate(context)
        if question is None:
            self._record("repair", "attempted", reason)
            instruction = REPAIR_INSTRUCTIONS.get(reason, "Задай один короткий вопрос о проверяемой детали условия или рассуждения.")
            repair_context = {**context, "repair_reason": reason, "repair_instruction": instruction}
            question, reason = self._candidate(repair_context)
        if question is not None:
            self._record("reply", "generated")
            return question
        self._record("reply", "unavailable", reason)
        raise ProviderFormatError("Модель не смогла подготовить проверенный вопрос. Попробуй отправить сообщение ещё раз.")

    @staticmethod
    def _learning_history(session):
        return [message for message in session.messages if message.role in {"user", "assistant"}
                and not (contains_control(message.content) or is_extraction_request(message.content)
                         or is_off_topic(message.content))]

    def _context(self, session, text, hint, study_context):
        history = self._learning_history(session)
        task = task_for_model(session.task)
        tutor_replies = [message.content for message in history if message.role == "assistant"][-32:]
        if session.learning_plan is None:
            session.learning_plan = make_plan(task)
        context = {"task": task, "student": text, "last_question": clean_context(session.last_question),
                   "history": [asdict(message) for message in history[-24:]],
                   "recent_questions": [question for reply in tutor_replies[-12:] if (question := reply_parts(reply)[1])],
                   "prior_tutor_replies": tutor_replies,
                   "task_family": session.learning_plan["topic"],
                   "forbidden_methods": session.learning_plan["forbidden_methods"],
                   "mistakes": clean_context(session.mistakes[-12:]), "completed_steps": clean_context(session.completed_steps[-16:]),
                   "difficulty": session.difficulty, "hint": hint, "dialogue_intent": "practice"}
        if study_context := clean_context(study_context):
            context["study_context"] = study_context
        return context

    def _save_notice(self, session, text, notice, request_id, fingerprint):
        expected_version = session.version
        session.messages.append(Message("action", text))
        if notice:
            session.messages.append(Message("notice", notice))
        session.version += 1
        response = session.public()
        self.store.save_turn(session, expected_version, request_id, fingerprint, response)
        return response

    def reply(self, session_id: str, *, text: str, request_id: str, expected_version: int, hint: bool = False,
              study_context: dict | None = None, change_subtopic: bool = False, practice=None, route=None) -> dict:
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
            if contains_control(text) or is_off_topic(text):
                self._record("reply", "context_return")
                return self._save_notice(session, text, RETURN_TO_TASK, request_id, fingerprint)
            if route is not None and not hint:
                result = route(session, text, change_subtopic)
                if result is not None:
                    return self._save_notice(session, text, result, request_id, fingerprint)
            direct = is_extraction_request(text)
            intent = dialogue_intent(text)
            wants_explanation = intent in EXPLANATION_INTENTS
            simplify = hint or intent == "simplify" or asks_for_simplification(text)
            if practice is not None and not hint and (session.choosing_subtopic or change_subtopic or not (direct or simplify)):
                action = practice(session, text, change_subtopic)
                if action is not None:
                    if action == "clarify":
                        session.choosing_subtopic = True
                        session.messages.append(Message("user", text))
                    else:
                        task, subtopic, difficulty, task_context = action
                        self._change_exercise(session, task, subtopic, difficulty, text, task_context)
                    session.version += 1
                    response = session.public()
                    self.store.save_turn(session, expected_version, request_id, fingerprint, response)
                    return response
            if session.status != "active":
                raise Conflict("Занятие завершено; начните новое")
            if not session.task or session.choosing_subtopic:
                raise Conflict("Сначала укажите подтему занятия")
            if not task_for_model(session.task):
                return self._save_notice(session, text, "Открой новый чат и введи условие задачи.", request_id, fingerprint)
            if session.turn_count >= 100:
                raise Conflict("Достигнут лимит занятия; начните новую сессию")
            context = self._context(session, text, hint, study_context)
            context["dialogue_intent"] = "practice" if direct else intent
            repeated_clarification = intent == "clarify" and any(
                message["role"] == "user" and message["content"] == text for message in context["history"]
            )
            evidence_turn = False
            if direct:
                self._record("reply", "direct_redirect")
                context.update(turn_kind="direct_answer_request", student="", hint=bool(hint or session.scaffold_depth),
                               scaffold_origin=session.scaffold_origin, scaffold_depth=session.scaffold_depth)
                question = self._audited_reply(context)
            elif not session.last_question and text == "С чего начать?" and hint:
                context.update(turn_kind="opening", student="", hint=False)
                question = self._audited_reply(context)
            elif wants_explanation and (not repeated_clarification or session.prerequisite_index is not None):
                session.hint_count = None if session.hint_count is None else session.hint_count + 1
                if intent == "clarify":
                    session.stuck_count += 1
                context.update(hint=False)
                question = self._audited_reply(context)
            elif simplify or intent == "clarify":
                if session.hint_count is not None:
                    session.hint_count += 1
                session.difficulty = max(1, session.difficulty - 1)
                if not session.scaffold_origin:
                    session.scaffold_origin = session.last_question
                session.scaffold_depth += 1
                session.stuck_count += 1
                if session.stuck_count > HELP_BEFORE_PREREQUISITE:
                    session.prerequisite_index = session.stuck_count - HELP_BEFORE_PREREQUISITE - 1
                contextual_intent = "simplify" if intent == "simplify" else "practice"
                stage = "prerequisite" if session.prerequisite_index is not None else "scaffold"
                if session.prerequisite_index is not None and session.prerequisite_index >= MAX_PREREQUISITE_QUESTIONS:
                    stage, contextual_intent = "prerequisite_pause", "clarify"
                context.update(turn_kind=stage, dialogue_intent=contextual_intent,
                               hint=True, difficulty=session.difficulty,
                               scaffold_origin=session.scaffold_origin, scaffold_depth=session.scaffold_depth)
                question = self._audited_reply(context)
                self._record("reply", "scaffold")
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
                    return self._save_notice(session, text, RETURN_TO_TASK, request_id, fingerprint)
                prerequisite = session.prerequisite_index is not None
                evidence_turn = not prerequisite
                if assessment.quality == "correct":
                    session.difficulty = min(3, session.difficulty + 1)
                elif assessment.quality in {"incorrect", "unclear"}:
                    session.difficulty = max(1, session.difficulty - 1)
                if not prerequisite and assessment.quality in {"correct", "partial"} and assessment.demonstrated_step:
                    if assessment.demonstrated_step not in session.completed_steps:
                        session.completed_steps.append(assessment.demonstrated_step)
                if assessment.misconception:
                    session.mistakes.append(assessment.misconception)
                if session.stuck_count and (
                    assessment.quality == "correct"
                    or (assessment.quality == "partial" and assessment.demonstrated_step)
                ):
                    context["scaffold_return_goal"] = session.scaffold_origin
                    session.scaffold_origin = ""
                    session.scaffold_depth = 0
                    session.stuck_count = 0
                    session.prerequisite_index = None
                elif prerequisite:
                    context.update(turn_kind="prerequisite", scaffold_origin=session.scaffold_origin)
                excluded = set(session.non_evidence_turns)
                student_history = [message.content for index, message in enumerate(session.messages)
                                   if index not in excluded and message.role == "user"
                                   and not (contains_control(message.content) or is_extraction_request(message.content)
                                            or is_off_topic(message.content))]
                if evidence_turn:
                    student_history.append(text)
                # Bind completion to student evidence. An explicit conclusion in the
                # latest message can reach VERIFY even if ASSESS quoted an earlier step.
                eligible = evidence_turn and assessment.should_verify(text, student_history)
                if eligible and radical_result_mismatch(context["task"], text):
                    eligible = False
                    self._record("completion", "rejected", "numeric_mismatch")
                confirmed = False
                if eligible:
                    try:
                        verdict = self.client.complete_json(prompts.VERIFY_COMPLETION, {
                            "task": context["task"], "student_history": student_history,
                            "tutor_history": context["prior_tutor_replies"],
                        })
                        confirmed = set(verdict) == {"confirmed"} and verdict["confirmed"] is True
                    except ProviderFormatError:
                        pass
                if confirmed:
                    session.status = "completed"
                    question = ""
                    self._record("reply", "completed")
                else:
                    context.update(assessment=asdict(assessment), difficulty=session.difficulty)
                    question = self._audited_reply(context)
            if not evidence_turn:
                session.non_evidence_turns.append(len(session.messages))
            session.messages.append(Message("user" if not direct else "action", text))
            if question:
                session.messages.append(Message("assistant", question))
                if anchor := reply_parts(question)[1]:
                    session.last_question = anchor
            session.turn_count += 1
            session.version += 1
            response = session.public()
            # Any provider failure before this point leaves the stored turn unchanged.
            self.store.save_turn(session, expected_version, request_id, fingerprint, response)
            return response

    def _change_exercise(self, session, task, subtopic, difficulty, text, study_context):
        if len(session.previous_exercises) >= 40:
            raise Conflict("В этом чате уже 40 заданий. Откройте новый чат по теме.")
        evidence = asdict(ExerciseEvidence.from_session(session)) if session.task else None
        session.previous_exercises.append({
            "task": session.task, "task_display": session.task_display,
            "task_after": session.task_after, "subtopic": session.subtopic,
            "messages": [asdict(message) for message in session.messages], "evidence": evidence,
            "mistakes": session.mistakes[-4:], "difficulty": session.difficulty,
        })
        session.task, session.subtopic, session.difficulty = task, subtopic, difficulty
        session.scenario_id, session.task_display = None, ""
        session.assessment_request = None
        session.status, session.turn_count, session.hint_count = "active", 0, 0
        session.learning_plan, session.last_question = make_plan(task), ""
        session.completed_steps, session.mistakes = [], []
        session.scaffold_origin, session.scaffold_depth = "", 0
        session.stuck_count, session.prerequisite_index, session.non_evidence_turns = 0, None, []
        session.exercise_number += 1
        session.choosing_subtopic, session.task_after = False, 1
        session.messages = [Message("user", text)]
        context = self._context(session, "", False, study_context)
        context["turn_kind"] = "opening"
        reply = self._audited_reply(context)
        session.last_question = reply_parts(reply)[1]
        session.messages.append(Message("assistant", reply))

