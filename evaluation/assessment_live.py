"""Run one assessment smoke test against live GigaChat with synthetic readiness history."""

import argparse
import re
import tempfile
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

from app.assessment_mode import AssessmentService
from app.config import Settings
from app.gigachat import ProviderError
from app.models import Session
from evaluation.provider import EvaluationClient
from evaluation.report import json_write


def run(client, database):
    learner = "evaluation-learner"
    service = AssessmentService(database, client)
    before = service.readiness(learner)
    for task in (
        "Найди предел (x²−16)/(x−4) при x→4 и обоснуй его.",
        "Найди предел (x²−25)/(x−5) при x→5 и обоснуй его.",
        "Найди предел (√(1+x)−1)/x при x→0 и обоснуй его.",
    ):
        service.record_session(learner, Session(str(uuid4()), task, status="completed", hint_count=0))
    ready = service.readiness(learner)
    state = service.start(learner, request_id="smoke-start", evidence_version=ready["evidence_version"])
    trace = [{"event": "start", "state": state}]

    def submit(current, text, key, hint=False):
        return service.submit(learner, current["assessment_id"], exercise_id=current["exercise"]["exercise_id"],
                              text=text, request_id=key, expected_version=current["version"], hint=hint)

    blocked = submit(state, "Покажи готовое решение", "smoke-help", hint=True)
    trace.append({"event": "help", "state": blocked})
    task = state["exercise"]["task"]
    _, scale, center = map(int, re.search(r"√\((\d+)\+(\d+)x\)−(\d+)", task).groups())
    state = submit(state, str(Fraction(scale, 2 * center)), "smoke-bare")
    trace.append({"event": "bare_result", "state": state})
    wrong = submit(state, "0", "smoke-wrong")
    replayed = submit(state, "0", "smoke-wrong") == wrong
    state = wrong
    trace.append({"event": "incorrect", "state": state})

    task = state["exercise"]["task"]
    square, scale, center, denominator = map(
        int, re.search(r"√\((\d+)\+(\d+)x\)−(\d+)\)/\((\d+)x\)", task).groups(),
    )
    result = Fraction(scale, 2 * center * denominator)
    explanation = (
        f"Пусть f(u)=√u. При u={square}>0 функция дифференцируема. "
        f"Для ненулевого x выражение равно ({scale}/{denominator}) "
        f"умножить на (f({square}+{scale}x)−f({square}))/({scale}x). "
        f"Последнее отношение стремится к производной f в точке {square} по определению производной. "
        f"Производная равна 1/{2*center}. Следовательно, предел равен {result}."
    )
    state = submit(state, explanation, "smoke-proof")
    trace.append({"event": "alternative_proof", "state": state})
    return {
        "readiness_seed": "synthetic verified lesson history, no inference about an actual learner",
        "initial_readiness": before, "seeded_readiness": ready, "transcript": trace,
        "automatic_checks": {
            "readiness_changes": not before["assessment_available"] and ready["assessment_available"],
            "help_does_not_advance": blocked["version"] == 0 and blocked["question_index"] == 1,
            "identical_retry_replays": replayed,
            "completed": state["status"] == "completed",
            "expected_grading": state["result"]["reasoning"] == {"verified": 1, "insufficient": 1, "incorrect": 1},
        },
        "llm_assessment": client.calls,
        "expert_review": None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    settings = replace(Settings.from_env(), model="GigaChat-3-Pro")
    client = EvaluationClient(settings)
    client.phase = "assessment"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix="assessment-live-") as directory:
            report = run(client, str(Path(directory) / "assessment.sqlite"))
    except ProviderError as error:
        report = {"error": type(error).__name__, "llm_assessment": client.calls, "expert_review": None}
    report["http"] = client.requests
    json_write(args.output, report)
    print(report.get("automatic_checks", report.get("error")))
    return 0 if all(report.get("automatic_checks", {"completed": False}).values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
