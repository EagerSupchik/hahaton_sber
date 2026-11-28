"""Interactive live evaluation. Each stdin line is a JSON student action."""

import argparse
import json
import sys
import tempfile
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from app.assessment_mode import AssessmentService
from app.config import Settings
from app.gigachat import ProviderError
from app.models import Session
from app.service import TutorService
from app.store import Conflict, Store
from app.topic_service import TopicService
from evaluation.provider import EvaluationClient
from evaluation.report import json_write


class Dialogue:
    def __init__(self, base, client):
        self.client = client
        self.observations = []
        self.tutor = TutorService(Store(str(base / "tutor.sqlite")), client, observe=self.observations.append)
        self.assess = AssessmentService(str(base / "assessment.sqlite"), client)
        self.topic = TopicService(str(base / "topic.sqlite"), self.tutor, {"limits": self.assess})
        self.state = {}
        self.mode = None

    def issue(self, command):
        op = command["op"]
        request_id = str(uuid4())
        self.client.phase = "tutor"
        if op == "exercise":
            self.state = self.tutor.create(scenario_id=command.get("scenario_id"), task=command.get("task"))
            self.mode = op
        elif op == "topic":
            self.state = self.topic.start("operator", opening_text=command["text"], request_id=request_id)
            self.mode = op
        elif op == "assessment_probe":
            self.mode = "assessment"
            for task in (
                "Найди предел (x²−16)/(x−4) при x→4 и обоснуй его.",
                "Найди предел (x²−25)/(x−5) при x→5 и обоснуй его.",
                "Найди предел (√(1+x)−1)/x при x→0 и обоснуй его.",
            ):
                self.assess.record_session("synthetic-readiness", Session(str(uuid4()), task, status="completed", hint_count=0))
            ready = self.assess.readiness("synthetic-readiness")
            self.state = self.assess.start("synthetic-readiness", evidence_version=ready["evidence_version"],
                                           request_id=request_id)
        elif op == "reply" and self.mode:
            self._reply(command, request_id)
        else:
            raise ValueError("Неизвестное действие или нет активной сессии")
        return self.state

    def _reply(self, command, request_id):
        state = self.state
        common = {"text": command["text"], "expected_version": state["version"], "request_id": request_id}
        hint = command.get("hint", False)
        if self.mode == "exercise":
            self.state = self.tutor.reply(state["id"], hint=hint, **common)
        elif self.mode == "topic" and state["status"] == "diagnosis":
            self.state = self.topic.answer_diagnostic("operator", state["trajectory_id"], **common)
        elif self.mode == "topic":
            self.state = self.topic.reply("operator", state["trajectory_id"], hint=hint, **common)
        else:
            self.client.phase = "assessment"
            self.state = self.assess.submit("synthetic-readiness", state["assessment_id"],
                                            exercise_id=state["exercise"]["exercise_id"], hint=hint, **common)


def public_console(state):
    console = {key: state[key] for key in ("status", "mode", "intent", "version", "difficulty", "notice",
               "task", "question", "question_index", "assessment_available") if key in state}
    if state.get("diagnostic"):
        console["diagnostic"] = state["diagnostic"]
    exercise = state.get("exercise")
    if exercise:
        console["exercise"] = {key: exercise[key] for key in ("topic", "difficulty", "task") if key in exercise}
    messages = state.get("messages") or (exercise or {}).get("messages")
    if messages:
        console["question"] = messages[-1]["content"]
    return console


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    client = EvaluationClient(replace(Settings.from_env(), model="GigaChat-3-Pro"))
    result = {"learner_source": "operator; next reply chosen after seeing the prior response",
              "assessment_readiness": "synthetic trusted sessions for the no-help probe only",
              "turns": [], "requests": client.requests, "llm_calls": client.calls, "expert": None}
    print("Готов. Укажите op: exercise, topic, assessment_probe или reply.", flush=True)
    with tempfile.TemporaryDirectory(prefix="shag-free-") as temp:
        runner = Dialogue(Path(temp), client)
        for line in sys.stdin:
            start, initial_calls = len(runner.observations), len(client.calls)
            command = None
            try:
                command = json.loads(line.strip())
                if command.get("op") == "quit":
                    break
                state = runner.issue(command)
                entry = {"command": command, "state": state, "events": runner.observations[start:],
                         "model_calls": len(client.calls) - initial_calls}
                print(json.dumps(public_console(state), ensure_ascii=False), flush=True)
            except (ValueError, KeyError, Conflict, ProviderError) as error:
                entry = {"command": command, "error": type(error).__name__,
                         "model_calls": len(client.calls) - initial_calls}
                print(json.dumps(entry), flush=True)
            result["turns"].append(entry)
            json_write(args.output, result)


if __name__ == "__main__":
    main()
