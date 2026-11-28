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
    asks_for_answer, is_generic_question, prepare_question, question_focus_key,
    question_structure_rejection,
)
from app.scenarios import SCENARIOS
from app.scaffolding import asks_for_simplification
from app.store import Conflict, Store


class ModelClient(Protocol):
    def complete_json(self, system: str, context: dict) -> dict: ...


AUDIT_REJECTIONS = {"leak", "generic", "repeat", "misaligned", "math_error", "format_or_policy"}
LOGGER = logging.getLogger(__name__)
NEUTRAL_REPAIR = (
    "Выбери один объект из условия или из последнего хода ученика и назови его словами. "
    "Спроси об одном свойстве или наблюдении, которое ученик может проверить сам. "
    "Начни сразу с вопроса. Без вступления, второго действия, нового метода или формулы. "
    "Не повторяй вопросы из recent_questions."
)
STUDY_GUIDANCE = "Можно продолжить с любого понятного места. Напиши, что ты уже заметил или где возникло затруднение."
REPAIR_INSTRUCTIONS = {
    "generic": "Назови один конкретный объект или шаг из текущего рассуждения.",
    "repeat": "Выбери другую предпосылку, которую ещё не проверяли.",
    "misaligned": "Привяжи вопрос к смыслу последней реплики и текущей сложности.",
    "question_shape": "Верни ровно один вопрос, который заканчивается знаком вопроса.",
    "markup_or_code": "Назови математический объект словами. Убери формулы и разметку.",
    "notation_not_in_source": "Назови математический объект словами.",
    "number_not_in_source": "Убери новые числа. Спроси об объекте из условия.",
    "multiple_clauses": "Начни сразу с одного короткого вопроса об одном объекте. Убери вступление, утверждения и второе действие.",
    "prescribed_method": "Спроси об одном наблюдении, не называя способ или формулу, которых ученик ещё не предложил.",
    "prescribed_step": "Убери готовое действие. Задай вопрос о детали, которую ученик может проверить сам.",
    "forbidden_method": "Выбери вопрос, не упоминающий запрещённый метод.",
    "format_or_policy": "Оставь один короткий вопрос простыми словами и без готового действия.",
    "invalid_format": "Верни только JSON-объект с одним строковым полем question.",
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

    def _candidate(self, context: dict) -> tuple[str | None, str, str]:
        stage = "guide"
        try:
            generated = self.client.complete_json(prompts.GUIDE, context)
            raw = generated.get("question") if set(generated) == {"question"} else None
            question = prepare_question(raw)
            if question != raw:
                self._record("structure", "normalized", "format")
            review = (context.get("study_context") or {}).get("assessment_submission", "")
            sources = context["student"] + "\n" + review
            rejection = question_structure_rejection(question, context["task"], sources,
                                                     focused_hint=context["hint_level"] == "focused")
            if rejection:
                self._record("structure", "rejected", rejection)
                return None, "structure", rejection
            if is_generic_question(question):
                self._record("pedagogy", "rejected", "generic")
                return None, "pedagogy", "generic"
            focus = question_focus_key(question)
            if any(focus == question_focus_key(previous) for previous in context["recent_questions"]):
                self._record("pedagogy", "rejected", "repeat")
                return None, "pedagogy", "repeat"

            stage = "audit"
            audit = self.client.complete_json(prompts.AUDIT, {
                "task": context["task"], "student_history": context["history"],
                "student": context["student"], "candidate_question": question,
                "last_question": context["last_question"], "hint": context["hint"],
                "turn_kind": context.get("turn_kind"), "scaffold_origin": context.get("scaffold_origin"),
                "scaffold_depth": context.get("scaffold_depth"), "hint_level": context["hint_level"],
                "after_guidance": context.get("after_guidance", False),
                "recent_questions": context["recent_questions"],
                "assessment_submission": review,
            })
            if set(audit) == {"safe", "reason"} and isinstance(audit["reason"], str):
                if audit["safe"] is True and audit["reason"] == "ok":
                    self._record("audit", "accepted", "ok")
                    return question, "audit", "ok"
                if audit["safe"] is False and audit["reason"] in AUDIT_REJECTIONS:
                    self._record("audit", "rejected", audit["reason"])
                    return None, "audit", audit["reason"]
        except ProviderFormatError:
            pass
        self._record(stage, "invalid", "invalid_format")
        return None, stage, "invalid_format"

    def _question(self, context: dict) -> str | None:
        depth = context.get("scaffold_depth", 0) if context.get("turn_kind") == "scaffold" else 0
        level = "focused" if depth >= 3 else "narrow" if depth else "observe"
        context = {**context, "hint_level": level}
        attempts = []
        candidate_context = context
        for attempt in range(3):
            try:
                question, stage, reason = self._candidate(candidate_context)
            except ProviderError:
                LOGGER.warning("tutor_question provider_error attempt=%d previous=%s", attempt + 1, attempts)
                raise
            if question is not None:
                self._record("reply", "generated")
                if attempts:
                    LOGGER.info("tutor_question recovered attempt=%d previous=%s", attempt + 1, attempts)
                return question
            attempts.append(f"{stage}:{reason}")
            if attempt == 2:
                break
            self._record("repair", "attempted", reason)
            instruction = REPAIR_INSTRUCTIONS.get(reason, NEUTRAL_REPAIR) if attempt == 0 else NEUTRAL_REPAIR
            candidate_context = {**context, "repair_reason": reason, "repair_instruction": instruction}
            if attempt == 1 and context["hint_level"] == "focused":
                candidate_context["hint_level"] = "narrow"
        self._record("reply", "unavailable", reason)
        reference = uuid4().hex[:10]
        LOGGER.warning("tutor_question rejected ref=%s level=%s attempts=%s", reference, level, attempts)
        return None

    @staticmethod
    def _append_question(session: Session, question: str | None) -> None:
        if question is None:
            session.messages.append(Message("guidance", STUDY_GUIDANCE))
        elif question:
            session.messages.append(Message("assistant", question))
            session.last_question = question

    @staticmethod
    def _context(session, text, hint, study_context):
        recent = [message for message in session.messages if message.role in {"user", "assistant"}][-24:]
        if session.learning_plan is None:
            session.learning_plan = make_plan(session.task)
        context = {"task": session.task, "student": text, "last_question": session.last_question,
                   "history": [asdict(message) for message in recent],
                   "recent_questions": [message.content for message in recent if message.role == "assistant"],
                   "learning_plan": session.learning_plan,
                   "mistakes": session.mistakes[-12:], "completed_steps": session.completed_steps[-16:],
                   "difficulty": session.difficulty, "hint": hint}
        if session.messages and session.messages[-1].role == "guidance":
            context["after_guidance"] = True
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
                               scaffold_origin=session.scaffold_origin, scaffold_depth=session.scaffold_depth)
                question = self._question(context)
            elif not session.last_question and text == "С чего начать?" and hint:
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
                if confirmed:
                    session.status = "completed"
                    question = ""
                    self._record("reply", "completed")
                else:
                    context.update(assessment=asdict(assessment), difficulty=session.difficulty)
                    question = self._question(context)
            session.messages.append(Message("user", text))
            self._append_question(session, question)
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
        self._append_question(session, self._question(context))

