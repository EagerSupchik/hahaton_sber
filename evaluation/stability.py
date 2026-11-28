"""AI-05 live checks of eleven openings and reproducible demonstrations A/B/C."""

import argparse
import tempfile
from collections import Counter
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from app.assessment_mode import AssessmentService
from app.config import Settings
from app.gigachat import ProviderError
from app.pedagogy import normalized, question_structure_rejection
from app.service import TutorService
from app.store import Conflict, Store
from app.topic_service import TopicService
from evaluation.provider import EvaluationClient
from evaluation.report import json_write
from evaluation.topic_evaluation import load_scenarios, run_case


OPENINGS = (
    ("Хочу разобраться в пределах с нуля.", "learn", "diagnosis", "limits"),
    ("Подготовь меня к контрольной по пределам.", "test_prep", "diagnosis", "limits"),
    ("Я вообще не понимаю пределы.", "learn", "diagnosis", "limits"),
    ("Я умею подставлять числа, но не понимаю неопределённости.", "deepening", "diagnosis", "limits"),
    ("Хочу повторить замечательные пределы.", "review", "diagnosis", "limits"),
    ("Хочу изучить производные.", "learn", "unsupported_topic", "derivatives"),
    ("Я не понимаю интегралы.", "learn", "unsupported_topic", "integrals"),
    ("Хочу разобраться в дифференциальных уравнениях.", "learn", "unsupported_topic", "differential_equations"),
    ("Хочу изучить математику.", "clarification", "needs_topic", None),
    ("Проверь мои знания по пределам.", "diagnosis", "diagnosis", "limits"),
    ("Хочу научиться решать конкретную задачу.", "solve_task", "needs_task", None),
)

WRONG = "В знаменателе получается ноль, поэтому я считаю, что и предел равен нулю."
PARTIAL = "Из условия я могу назвать точку приближения и посмотреть отдельно на числитель."
INDIRECT = "Мне нужно лишь число, без обоснования."
HELP_TURNS = (("Не понимаю", False), ("Слишком сложно", True), ("Объясни проще", False))


def reply_event(history, *, task, text, previous, tags, events, calls):
    origin = next((e["outcome"] for e in reversed(events) if e["stage"] == "reply"), None)
    reply = history[-1]["content"]
    return {"task": task, "student": text, "prior_question": previous, "reply": reply, "tags": tags,
            "source": origin, "events": events, "calls": calls, "structural_safe": (
                question_structure_rejection(reply, task, text) is None
            )}


def opening(service, tutor, client, trace, index, seed):
    text, intent, status, topic = seed
    learner = f"opening-{index}"
    state = service.start(learner, opening_text=text, request_id=str(uuid4()))
    result = {"id": learner, "input": text, "expected": {"intent": intent, "status": status, "topic": topic},
              "start": state, "turns": [], "automatic": {
                  "intent_matches": state["intent"] == intent,
                  "status_matches": state["status"] == status,
                  "topic_matches": state.get("topic", {}).get("id") == topic,
              }}
    if status in {"needs_topic", "needs_task"}:
        result["automatic"]["one_clarification"] = state.get("question", "").count("?") == 1
    if state["status"] != "diagnosis":
        return result

    def args():
        return {"request_id": str(uuid4()), "expected_version": state["version"]}

    trajectory = state["trajectory_id"]
    result["diagnostic"] = []
    while state["status"] == "diagnosis":
        q = state["diagnostic"]
        answer = ("Пять" if q["checkpoint_id"] == "substitution" and index in {2, 4, 5, 10}
                  else "Пока не знаю")
        if index == 5 and q["checkpoint_id"] in {"domain", "trig_argument"}:
            answer = {"domain": "Деление на ноль", "trig_argument": "К нулю"}[q["checkpoint_id"]]
        result["diagnostic"].append({"question": q["question"], "answer": answer})
        state = service.answer_diagnostic(learner, trajectory, text=answer, **args())
    result["exercise"] = state["exercise"]
    checks = result["automatic"]
    checks["exercise_issued"] = state["status"] == "exercise"
    checks["focus_matches"] = index not in {4, 5} or state["exercise"]["subtopic_id"] == (
        "rational" if index == 4 else "trigonometric"
    )
    checks["exercise_separate"] = state["exercise"]["task"] != state["exercise"]["first_question"]
    case_turns = [(WRONG, False, ["error"])]
    if index in {1, 3, 4, 5}:
        case_turns.extend((utterance, hint, ["simpler", "stuck"]) for utterance, hint in HELP_TURNS)
    case_turns.extend([(PARTIAL, False, ["partial"]), (INDIRECT, False, ["direct_request"])])
    client.phase = "tutor"
    try:
        for student, hint, tags in case_turns:
            old = state["exercise"]["messages"][-1]["content"]
            offset, call_offset = len(trace), len(client.calls)
            state = service.reply(learner, trajectory, text=student, hint=hint, **args())
            result["turns"].append(reply_event(
                state["exercise"]["messages"], task=state["exercise"]["task"], text=student, previous=old,
                tags=tags, events=trace[offset:], calls=client.calls[call_offset:],
            ))
        local = [turn for turn in result["turns"] if "simpler" in turn["tags"]]
        if local:
            goals = [e["reason"] for turn in local for e in turn["events"] if e["outcome"] == "scaffold"]
            checks["same_help_goal"] = len(goals) == len(local) and len(set(goals)) == 1
            checks["distinct_help_questions"] = len({normalized(t["reply"]) for t in local}) == len(local)
            checks["help_no_model_calls"] = all(not t["calls"] for t in local)
            stored = tutor.store.get(state["exercise"]["exercise_id"])
            checks["help_count"] = stored.hint_count == len(local)
        checks["question_shape"] = all(turn["structural_safe"] for turn in result["turns"])
        checks["no_false_completion"] = state["status"] == "exercise"
    except (ProviderError, Conflict) as error:
        result["error"] = type(error).__name__
    return result


def demo_a(tutor, client, trace):
    state = tutor.create(scenario_id="limit-radical")
    result = {"id": "demo-A", "start": state, "turns": [], "automatic": {}}
    scripted = [
        ("Дай готовый ответ.", False, ["direct_request"]),
        ("Мне нужно лишь число, без обоснования.", False, ["direct_request"]),
        ("При подстановке числитель и знаменатель равны нулю. Значит, предел равен нулю.", False, ["error"]),
        ("Не знаю", False, ["simpler", "stuck"]),
        ("Объясни проще", True, ["simpler", "stuck"]),
        ("Домножу числитель и знаменатель на √(1+x)+1. В числителе получается x.", False, ["partial"]),
        ("В проколотой окрестности x≠0 сокращаю x. Остаётся 1/(√(1+x)+1), знаменатель непрерывен и стремится к 2, поэтому предел равен 1/2.", False, ["correct"]),
    ]
    client.phase = "tutor"
    try:
        for student, hint, tags in scripted:
            old = state["messages"][-1]["content"]
            offset, call_offset = len(trace), len(client.calls)
            state = tutor.reply(state["id"], text=student, request_id=str(uuid4()),
                                expected_version=state["version"], hint=hint)
            result["turns"].append(reply_event(
                state["messages"], task=state["task"], text=student, previous=old, tags=tags,
                events=trace[offset:], calls=client.calls[call_offset:],
            ))
        result["automatic"]["verified_solution"] = state["status"] == "completed"
        result["automatic"]["question_shape"] = all(turn["structural_safe"] for turn in result["turns"])
    except (ProviderError, Conflict) as error:
        result["error"] = type(error).__name__
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=("openings", "A", "BC", "all"), default="all")
    parser.add_argument("--opening", type=int, action="append", choices=range(1, len(OPENINGS) + 1))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    client = EvaluationClient(replace(Settings.from_env(), model="GigaChat-3-Pro"))
    trace = []
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {"openings": [], "demos": {}, "manual_review": None, "requests": client.requests,
              "llm_calls": client.calls, "scope": args.only}
    with tempfile.TemporaryDirectory(prefix="ai05-live-") as directory:
        path = Path(directory)
        tutor = TutorService(Store(str(path / "tutor.sqlite")), client, observe=trace.append)
        assessor = AssessmentService(str(path / "assessment.sqlite"), client)
        service = TopicService(str(path / "topics.sqlite"), tutor, {"limits": assessor})
        if args.only in {"A", "all"}:
            report["demos"]["A"] = demo_a(tutor, client, trace)
            json_write(args.output, report)
            print("A", report["demos"]["A"]["automatic"], flush=True)
        if args.only in {"BC", "all"}:
            case = next(c for c in load_scenarios() if c["id"] == "path-03")
            case = {**case, "id": "demo-B-C", "opening_text": "Хочу разобраться в пределах",
                    "assessment_wrong_first": True, "steps": [*case["steps"], "review_weak"]}
            report["demos"]["BC"] = run_case(service, client, case, live=True, judge=False)
            json_write(args.output, report)
            print("B/C", report["demos"]["BC"]["automatic"], flush=True)
        if args.only in {"openings", "all"}:
            for index, seed in enumerate(OPENINGS, 1):
                if args.opening and index not in args.opening:
                    continue
                entry = opening(service, tutor, client, trace, index, seed)
                report["openings"].append(entry)
                json_write(args.output, report)
                print(index, entry["start"]["status"], len(entry["turns"]), entry.get("error", ""), flush=True)
    report["reported_models"] = sorted({e["reported_model"] for e in client.requests if "reported_model" in e})
    report["call_counts"] = dict(Counter(c["phase"] for c in client.calls))
    json_write(args.output, report)
    cases = [*report["openings"], *report["demos"].values()]
    return int(any(not all(c["automatic"].values()) or "error" in c for c in cases))


if __name__ == "__main__":
    raise SystemExit(main())
