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
from app.pedagogy import asks_for_answer, direct_hint_rejection, normalized, prepare_question, reply_parts
from app.scenarios import SCENARIOS
from app.scaffolding import asks_for_simplification, asks_where_to_start, dialogue_intent
from app.store import Conflict, Store


class ModelClient(Protocol):
    def complete_json(self, system: str, context: dict) -> dict: ...


LOGGER = logging.getLogger(__name__)
STUDY_GUIDANCE = "Можно продолжить разбор."
AUDIT_REJECTIONS = {"leak", "math_error"}
AUDIT_ADVISORIES = {"generic", "repeat", "misaligned", "format_or_policy"}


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

    def _candidate(self, system: str, context: dict) -> tuple[str | None, str, str]:
        try:
            generated = self.client.complete_json(system, context)
        except ProviderFormatError:
            return None, "guide", "invalid_format"
        if set(generated) not in ({"question"}, {"explanation", "question"}) or any(
            not isinstance(value, str) for value in generated.values()
        ):
            return None, "guide", "invalid_format"
        if "explanation" in generated:
            explanation, question = generated["explanation"].strip(), generated["question"].strip()
        else:
            explanation, question = reply_parts(generated["question"].strip())
            if not question:
                explanation, question = "", explanation
        question = prepare_question(question)
        reply = " ".join(part for part in (explanation, question) if part)
        if not reply:
            return None, "guide", "invalid_format"
        if reason := direct_hint_rejection(reply, context["task"], context["student"]):
            return None, "structure", reason
        intent = context["dialogue_intent"]
        key = normalized(question).rstrip("?.! ")
        last_key = normalized(context["last_question"]).rstrip("?.! ")
        explaining_current = explanation and intent in {"clarify", "purpose"} and key == last_key
        if key and not explaining_current and any(
            key == normalized(previous).rstrip("?.! ") for previous in context["recent_questions"]
        ):
            return None, "pedagogy", "repeat"
        if not key and any(message["role"] == "assistant" and normalized(message["content"]) == normalized(reply)
                           for message in context["history"]):
            return None, "pedagogy", "repeat"

        try:
            audit = self.client.complete_json(prompts.AUDIT, {
                "task": context["task"], "student_history": context["history"], "student": context["student"],
                "candidate_reply": reply, "dialogue_intent": intent, "last_question": context["last_question"],
                "hint": context["hint"], "hint_level": context["hint_level"],
                "prior_tutor_replies": [message["content"] for message in context["history"] if message["role"] == "assistant"],
            })
        except ProviderFormatError:
            self._record("audit", "invalid", "invalid_format")
        except ProviderError:
            self._record("audit", "invalid", "provider_error")
        else:
            reason = audit.get("reason")
            verdict = audit.get("safe")
            if verdict is False and isinstance(reason, str):
                if reason in AUDIT_REJECTIONS:
                    return None, "audit", reason
                if reason in AUDIT_ADVISORIES:
                    self._record("audit", "advisory", reason)
            elif verdict is True and reason == "ok":
                self._record("audit", "accepted", "ok")
        return reply, "guide", "ok"

    def _question(self, context: dict) -> str | None:
        depth = context.get("scaffold_depth", 0) if context.get("turn_kind") == "scaffold" else 0
        level = "focused" if depth >= 3 else "narrow" if depth else "observe"
        context = {**context, "hint_level": level}
        attempts = []
        recover = context.get("after_guidance") and context.get("turn_kind") in {"scaffold", "opening", "continue"}
        for attempt in range(2):
            system = prompts.RECOVER_GUIDE if recover or attempt else prompts.GUIDE
            candidate_context = context
            if system == prompts.RECOVER_GUIDE:
                candidate_context = {
                    key: value for key, value in context.items()
                    if key not in {"learning_plan", "mistakes", "assessment", "scaffold_return_goal"}
                }
                candidate_context.update(last_question="", scaffold_origin="")
            if attempts:
                candidate_context = {**candidate_context, "repair_reason": reason}
            try:
                reply, stage, reason = self._candidate(system, candidate_context)
            except ProviderError:
                LOGGER.warning("tutor_question provider_error attempt=%d previous=%s", attempt + 1, attempts)
                raise
            if reply is not None:
                self._record("reply", "generated")
                if attempts:
                    LOGGER.info("tutor_question recovered attempt=%d previous=%s", attempt + 1, attempts)
                return reply
            outcome = "invalid" if reason in {"invalid_format", "provider_error"} else "rejected"
            self._record(stage, outcome, reason)
            attempts.append(f"{stage}:{reason}")
            if attempt == 0:
                self._record("repair", "attempted", reason)
        self._record("reply", "unavailable", reason)
        reference = uuid4().hex[:10]
        LOGGER.warning("tutor_question rejected ref=%s level=%s attempts=%s", reference, level, attempts)
        return None

    @staticmethod
    def _guidance_pending(session: Session) -> bool:
        return next((message.role for message in reversed(session.messages)
                     if message.role in {"assistant", "guidance"}), None) == "guidance"

    @staticmethod
    def _append_question(session: Session, reply: str | None) -> None:
        if reply is None:
            if not TutorService._guidance_pending(session):
                session.messages.append(Message("guidance", STUDY_GUIDANCE))
        elif reply:
            session.messages.append(Message("assistant", reply))
            if question := reply_parts(reply)[1]:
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
        if TutorService._guidance_pending(session):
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

