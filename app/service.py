"""Session orchestration, independently testable with an injected model client."""

import hashlib
import json
import threading
from dataclasses import asdict
from typing import Protocol
from uuid import uuid4

from app import prompts
from app.gigachat import ProviderError, ProviderFormatError
from app.models import Assessment, Message, Session
from app.pedagogy import asks_for_answer, question_is_structurally_safe, question_key, safe_fallback
from app.scenarios import SCENARIOS
from app.store import Conflict, Store


class ModelClient(Protocol):
    def complete_json(self, system: str, context: dict) -> dict: ...


class TutorService:
    def __init__(self, store: Store, client: ModelClient):
        self.store = store
        self.client = client
        # Fixed lock stripes avoid retaining a lock for every historical session.
        self._locks = [threading.Lock() for _ in range(64)]

    def create(self, *, scenario_id: str | None = None, task: str | None = None) -> dict:
        if bool(scenario_id) == bool(task):
            raise ValueError("Укажите либо scenario_id, либо собственную задачу")
        if scenario_id:
            scenario = next((item for item in SCENARIOS if item["id"] == scenario_id), None)
            if scenario is None:
                raise ValueError("Неизвестный сценарий")
            task = scenario["task"]
        if not isinstance(task, str) or not 10 <= len(task.strip()) <= 4000:
            raise ValueError("Условие должно содержать от 10 до 4000 символов")
        first = "Что требуется найти или обосновать в этой задаче и с какого наблюдения ты бы начал?"
        session = Session(id=str(uuid4()), task=task.strip(), scenario_id=scenario_id,
                          messages=[Message("assistant", first)], last_question=first)
        self.store.create(session)
        return session.public()

    def _question(self, context: dict, fallback_kind: str, recent: set[str]) -> str:
        for retry in (False, True):
            try:
                generated = self.client.complete_json(prompts.GUIDE, {**context, "retry": retry})
                question = generated.get("question") if set(generated) == {"question"} else None
                if not isinstance(question, str):
                    continue
                question = question.strip()
                if not question_is_structurally_safe(question) or question_key(question) in recent:
                    continue
                audit = self.client.complete_json(prompts.AUDIT, {
                    "task": context["task"], "student_history": context["history"],
                    "student": context["student"], "candidate_question": question})
                if set(audit) == {"safe"} and audit["safe"] is True:
                    return question
            except ProviderFormatError:
                continue
            except ProviderError:
                if not retry:
                    raise
                break
        return safe_fallback(fallback_kind, recent)

    def reply(self, session_id: str, *, text: str, request_id: str, expected_version: int, hint: bool = False) -> dict:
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
            history = session.messages[-24:]
            recent_questions = [message.content for message in history if message.role == "assistant"][-3:]
            recent = {question_key(question) for question in recent_questions}
            context = {"task": session.task, "student": text,
                       "history": [asdict(message) for message in history], "recent_questions": recent_questions,
                       "mistakes": session.mistakes[-12:], "completed_steps": session.completed_steps[-16:],
                       "difficulty": session.difficulty, "hint": hint}
            if asks_for_answer(text):
                question = safe_fallback("direct_answer", recent)
            elif hint:
                session.difficulty = max(1, session.difficulty - 1)
                context["difficulty"] = session.difficulty
                question = self._question(context, "hint", recent)
            else:
                try:
                    assessment = Assessment.parse(self.client.complete_json(prompts.ASSESS, context))
                except (ValueError, ProviderFormatError):
                    assessment = Assessment("unclear", "", "", False, False, "", "")
                if assessment.quality == "correct":
                    session.difficulty = min(3, session.difficulty + 1)
                    if assessment.demonstrated_step and assessment.demonstrated_step not in session.completed_steps:
                        session.completed_steps.append(assessment.demonstrated_step)
                elif assessment.quality in {"incorrect", "unclear", "partial"}:
                    session.difficulty = max(1, session.difficulty - 1)
                if assessment.misconception:
                    session.mistakes.append(assessment.misconception)
                student_history = [message.content for message in session.messages if message.role == "user"] + [text]
                # Quote checks bind completion to actual student evidence, never model prose.
                eligible = (assessment.quality == "correct" and assessment.is_final and assessment.reasoning_valid
                            and bool(assessment.conclusion_quote.strip()) and assessment.conclusion_quote in text
                            and len(assessment.reasoning_quote.strip()) >= 8
                            and any(assessment.reasoning_quote in message for message in student_history))
                confirmed = False
                if eligible:
                    try:
                        verdict = self.client.complete_json(prompts.VERIFY_COMPLETION, {"task": session.task, "student_history": student_history})
                        confirmed = set(verdict) == {"confirmed"} and verdict["confirmed"] is True
                    except ProviderFormatError:
                        pass
                if confirmed:
                    session.status = "completed"
                    question = "Как бы ты объяснил ход своего решения другому студенту?"
                else:
                    context.update(assessment=asdict(assessment), difficulty=session.difficulty)
                    question = self._question(context, assessment.quality, recent)
            session.messages.extend([Message("user", text), Message("assistant", question)])
            session.last_question = question
            session.turn_count += 1
            session.version += 1
            response = session.public()
            # Any provider failure before this point leaves the stored turn unchanged.
            self.store.save_turn(session, expected_version, request_id, fingerprint, response)
            return response

