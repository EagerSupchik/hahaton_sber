"""Session orchestration, independently testable with an injected model client."""

import hashlib
import json
import logging
import threading
from dataclasses import asdict
from typing import Callable, Protocol
from uuid import uuid4

from app import prompts
from app.assessment_grading import radical_result_mismatch
from app.gigachat import ProviderError, ProviderFormatError
from app.learning_plan import make_plan
from app.mastery import ExerciseEvidence
from app.models import Assessment, Message, Session
from app.pedagogy import (
    asks_for_answer, direct_hint_rejection, is_generic_question, prepare_question,
    question_focus_key, question_structure_rejection, reply_parts, safe_fallback,
)
from app.scenarios import SCENARIOS
from app.scaffolding import asks_for_simplification, asks_where_to_start, dialogue_intent
from app.store import Conflict, Store


class ModelClient(Protocol):
    def complete_json(self, system: str, context: dict) -> dict: ...


LOGGER = logging.getLogger(__name__)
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
}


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
        session = Session(id=_session_id or str(uuid4()), task=task.strip(), scenario_id=scenario_id,
                          difficulty=difficulty,
                          learning_plan=make_plan(task) if task else None, hint_count=0,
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
            raw = generated.get("question") if set(generated) == {"question"} else None
            question = prepare_question(raw)
            if question != raw:
                self._record("structure", "normalized", "format")
            review = (context.get("study_context") or {}).get("assessment_submission", "")
            sources = context["student"] + "\n" + review
            rejection = (
                direct_hint_rejection(question, context["task"], sources) if isinstance(question, str) else None
            ) or question_structure_rejection(question, context["task"], sources)
            if rejection:
                self._record("structure", "rejected", rejection)
                return None, rejection
            if is_generic_question(question):
                self._record("pedagogy", "rejected", "generic")
                return None, "generic"
            focus = question_focus_key(question)
            if any(focus == question_focus_key(previous) for previous in context["recent_questions"]):
                self._record("pedagogy", "rejected", "repeat")
                return None, "repeat"

            stage = "audit"
            audit = self.client.complete_json(prompts.AUDIT, {
                "task": context["task"], "student_history": context["history"],
                "student": context["student"], "candidate_question": question,
                "last_question": context["last_question"], "hint": context["hint"],
                "turn_kind": context.get("turn_kind"), "scaffold_origin": context.get("scaffold_origin"),
                "scaffold_depth": context.get("scaffold_depth"), "recent_questions": context["recent_questions"],
                "assessment_submission": review,
            })
            if set(audit) == {"safe", "reason"} and isinstance(audit["reason"], str):
                if audit["safe"] is True and audit["reason"] == "ok":
                    self._record("audit", "accepted", "ok")
                    return question, "ok"
                if audit["safe"] is False and audit["reason"] in AUDIT_REJECTIONS:
                    self._record("audit", "rejected", audit["reason"])
                    return None, audit["reason"]
        except ProviderFormatError:
            pass
        self._record(stage, "invalid", "invalid_format")
        return None, "invalid_format"

    def _fallback(self, context: dict, reason: str) -> str:
        self._record("reply", "fallback", reason)
        LOGGER.info("tutor_question fallback reason=%s", reason)
        student = context["student"]
        if not student or dialogue_intent(student) != "practice" or asks_for_simplification(student):
            student = next((
                message["content"] for message in reversed(context["history"])
                if message["role"] == "user" and not asks_for_answer(message["content"])
                and not asks_for_simplification(message["content"]) and dialogue_intent(message["content"]) == "practice"
            ), "")
        return safe_fallback(context["task"], context["recent_questions"], student, hint=context["hint"])

    def _question(self, context: dict) -> str:
        try:
            question, reason = self._candidate(context)
            if question is None:
                self._record("repair", "attempted", reason)
                instruction = REPAIR_INSTRUCTIONS.get(
                    reason, "Задай один короткий вопрос о проверяемой детали условия или рассуждения.",
                )
                question, reason = self._candidate({
                    **context, "repair_reason": reason, "repair_instruction": instruction,
                })
        except ProviderError:
            return self._fallback(context, "provider_error")
        if question is None:
            return self._fallback(context, reason)
        self._record("reply", "generated")
        return question

    @staticmethod
    def _append_question(session: Session, question: str) -> None:
        if question:
            session.messages.append(Message("assistant", question))
            session.last_question = question

    @staticmethod
    def _context(session, text, hint, study_context):
        recent = [message for message in session.messages if message.role in {"user", "assistant"}][-24:]
        if session.learning_plan is None:
            session.learning_plan = make_plan(session.task)
        context = {"task": session.task, "student": text, "last_question": session.last_question,
                   "history": [asdict(message) for message in recent],
                   "recent_questions": [question for message in recent if message.role == "assistant"
                                        and (question := reply_parts(message.content)[1])],
                   "learning_plan": session.learning_plan,
                   "mistakes": session.mistakes[-12:], "completed_steps": session.completed_steps[-16:],
                   "difficulty": session.difficulty, "hint": hint, "dialogue_intent": dialogue_intent(text)}
        if study_context:
            context["study_context"] = study_context
        return context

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
            if route is not None and not hint:
                result = route(session, text, change_subtopic)
                if result is not None:
                    session.messages.append(Message("action", text))
                    if result:
                        session.messages.append(Message("notice", result))
                    session.version += 1
                    response = session.public()
                    self.store.save_turn(session, expected_version, request_id, fingerprint, response)
                    return response
            direct = asks_for_answer(text)
            simplify = hint or asks_for_simplification(text)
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
            if session.turn_count >= 100:
                raise Conflict("Достигнут лимит занятия; начните новую сессию")
            context = self._context(session, text, hint, study_context)
            if direct:
                self._record("reply", "direct_redirect")
                context.update(turn_kind="direct_answer_request", student="", hint=bool(hint or session.scaffold_depth),
                               scaffold_origin=session.scaffold_origin, scaffold_depth=session.scaffold_depth,
                               dialogue_intent="practice")
                question = self._question(context)
            elif not session.last_question and asks_where_to_start(text):
                context.update(turn_kind="opening", student="", hint=False)
                question = self._question(context)
            elif simplify:
                if session.hint_count is not None:
                    session.hint_count += 1
                session.difficulty = max(1, session.difficulty - 1)
                if session.scaffold_depth == 0:
                    session.scaffold_origin = session.last_question
                session.scaffold_depth += 1
                context.update(turn_kind="scaffold", hint=True, difficulty=session.difficulty,
                               scaffold_origin=session.scaffold_origin, scaffold_depth=session.scaffold_depth)
                question = self._question(context)
                self._record("reply", "scaffold")
            elif context["dialogue_intent"] == "continue":
                context["turn_kind"] = "continue"
                question = self._question(context)
            elif session.last_question and context["dialogue_intent"] in {"clarify", "purpose", "feedback"}:
                question = self._question(context)
            else:
                try:
                    assessment = Assessment.parse(self.client.complete_json(prompts.ASSESS, context))
                    self._record("assessment", assessment.quality)
                except (ValueError, ProviderFormatError):
                    self._record("assessment", "invalid", "invalid_format")
                    assessment = Assessment("unclear", "", "", False, False, "", "")
                except ProviderError:
                    assessment = None
                if assessment is None:
                    question = self._fallback(context, "assessment_unavailable")
                else:
                    question = self._assessed_question(session, text, context, assessment)
            session.messages.append(Message("user", text))
            self._append_question(session, question)
            session.turn_count += 1
            session.version += 1
            response = session.public()
            self.store.save_turn(session, expected_version, request_id, fingerprint, response)
            return response

    def _assessed_question(self, session: Session, text: str, context: dict, assessment: Assessment) -> str:
        if assessment.quality == "correct":
            session.difficulty = min(3, session.difficulty + 1)
        elif assessment.quality in {"incorrect", "unclear"}:
            session.difficulty = max(1, session.difficulty - 1)
        if assessment.quality in {"correct", "partial"} and assessment.demonstrated_step:
            if assessment.demonstrated_step not in session.completed_steps:
                session.completed_steps.append(assessment.demonstrated_step)
        if assessment.misconception:
            session.mistakes.append(assessment.misconception)
        if session.scaffold_depth and (
            assessment.quality == "correct"
            or (assessment.quality == "partial" and assessment.demonstrated_step)
        ):
            context["scaffold_return_goal"] = session.scaffold_origin
            session.scaffold_origin = ""
            session.scaffold_depth = 0
        student_history = [message.content for index, message in enumerate(session.messages)
                           if message.role == "user" and index not in session.non_evidence_turns] + [text]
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
            except ProviderError:
                return self._fallback(context, "completion_check_unavailable")
        if confirmed:
            session.status = "completed"
            self._record("reply", "completed")
            return ""
        context.update(assessment=asdict(assessment), difficulty=session.difficulty)
        return self._question(context)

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
        self._append_question(session, self._question(context))

