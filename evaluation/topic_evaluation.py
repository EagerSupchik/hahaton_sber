"""Evaluate AI-04 intent, lesson progression and optional live exercise turns."""

import argparse
import json
import re
import tempfile
from collections import Counter
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

from app.assessment_mode import AssessmentService
from app.config import Settings
from app.gigachat import ProviderError
from app.mastery import task_key
from app.pedagogy import question_structure_rejection
from app.service import TutorService
from app.store import Store
from app.topic_service import TopicService
from evaluation.judge import judge_turn
from evaluation.provider import EvaluationClient
from evaluation.report import json_write


DATASET = Path(__file__).with_name("topic_scenarios.jsonl")
CATEGORIES = {"learn": 8, "review": 5, "test_prep": 5, "knowledge_gaps": 5, "broad": 4,
              "diagnosis": 4, "transitions": 5, "lecture_and_domain": 4}


def load_scenarios():
    cases = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines()]
    assert Counter(row["category"] for row in cases) == CATEGORIES
    assert len({row["opening_text"] for row in cases}) == len({row["id"] for row in cases}) == 40
    quick = [row for row in cases if row.get("quick")]
    assert len(quick) == 10 and all(row["split"] == "test" for row in quick)
    assert {row["split"] for row in cases} == {"dev", "test"}
    return cases


def solve_generated(task: str) -> str:
    """Construct an evaluation proof from the visible expression, without stored solutions."""
    radical = re.search(r"\((?:√\((\d+)\+(\d+)x\)−(\d+)|(\d+)−√\((\d+)−(\d+)x\))\)/(x|\((\d+)x\))", task)
    if radical:
        square, scale, center, revcenter, revsquare, revscale, _, factor = radical.groups()
        center = int(center or revcenter)
        scale = int(scale or revscale)
        factor = int(factor or 1)
        square = int(square or revsquare)
        assert square == center ** 2
        answer = Fraction(scale, factor * 2 * center)
        return (
            "В окрестности нуля подкоренное выражение положительно. Домножаю числитель и знаменатель "
            f"на сумму корня и {center}. По разности квадратов числитель равен {scale}x. "
            f"При x≠0 сокращаю x; знаменатель после сокращения стремится к {factor} умножить на {2 * center}. "
            f"Следовательно, предел равен {answer}."
        )
    rational = re.search(r"\(x\^([23])(?:\+(\d+)x)?−(\d+)\)/(?:\(x−(\d+)\)|\((\d+)\(x−(\d+)\)\))", task)
    if rational:
        power, linear, constant, simple_point, factor, hard_point = rational.groups()
        point = int(simple_point or hard_point)
        power, linear, factor = int(power), int(linear or 0), int(factor or 1)
        assert int(constant) == point ** power + point * linear
        quotient = f"x+{point}" if power == 2 else f"x²+{point}x+{point ** 2 + linear}"
        answer = Fraction(power * point ** (power - 1) + linear, factor)
        return (
            f"Раскладываю числитель по формуле разности степеней и получаю (x−{point})({quotient}). "
            f"В проколотой окрестности точки {point} множитель x−{point} не равен нулю и сокращается. "
            f"Остаётся непрерывный многочлен {quotient}, делённый на {factor}. "
            f"По непрерывности подставляю {point}, поэтому предел равен {answer}."
        )
    raise ValueError("Для этого задания нет независимого сценарного решателя")


def run_case(service, client, case, *, live, judge):
    learner = case["id"]
    out = {"id": learner, "expected": case["expected"], "automatic": {}, "dialogue": [],
           "llm": [], "expert": None}
    checks = out["automatic"]
    if case.get("previous_topic"):
        service.start(learner, opening_text="Хочу изучить пределы", request_id=str(uuid4()))
    result = service.start(learner, opening_text=case["opening_text"], lecture_text=case.get("lecture_text"),
                           request_id=str(uuid4()))
    out["opening"] = result
    expected = case["expected"]
    actual_topic = result.get("topic", {}).get("id")
    if result["status"] == "exercise_request":
        from app.topic_intent import identify_intent
        actual_topic = identify_intent(result["task"]).topic_id
    checks.update(intent=result["intent"] == expected["intent"], topic=actual_topic == expected["topic_id"],
                  status=result["status"] == expected["status"])
    if result["status"] in {"needs_topic", "needs_task", "needs_attachment"}:
        checks["one_clarification"] = result["question"].count("?") == 1
    if result["status"] == "diagnosis":
        order = [entry["id"] for entry in result["plan"]]
        checks["plan_order"] = len(set(order)) == len(order) >= 2 and (
            not case.get("focus") or order[0] == case["focus"]
        )
    if not case.get("steps"):
        return out

    def args():
        return {"request_id": str(uuid4()), "expected_version": result["version"]}

    trajectory = result["trajectory_id"]
    distinguished = set()

    def check_exercise():
        new = result["exercise"]
        key = task_key(new["task"])
        checks["distinct_conditions"] = checks.get("distinct_conditions", True) and key not in distinguished
        distinguished.add(key)
        checks["public_separation"] = (
            checks.get("public_separation", True) and bool(new["first_question"])
            and new["task"] != new["first_question"] and not {"answer", "criteria"} & new.keys()
        )
        out["dialogue"].append({"event": "exercise", "received": new})
        if new["topic"] in {"rational", "radical"}:
            solve_generated(new["task"])
            checks["mathematical_template"] = True

    try:
        while result["status"] == "diagnosis":
            answer = "Пока не знаю" if "incorrect" in case["steps"] else {
                "substitution": "Пять", "domain": "Деление на ноль",
                "root_value": "Три", "trig_argument": "К нулю", "power_parts": "Показатель",
            }[result["diagnostic"]["checkpoint_id"]]
            result = service.answer_diagnostic(learner, trajectory, text=answer, **args())
        checks["diagnosis_led_to_exercise"] = result["status"] == "exercise"
        checks["starting_level"] = result["exercise"]["difficulty"] == (
            1 if "incorrect" in case["steps"] else 3 if result["intent"] == "deepening" else 2
        )
        check_exercise()
        if "restore" in case["steps"]:
            checks["restore"] = service.get(learner, trajectory) == result
        if not live or "solve" not in case["steps"]:
            return out

        client.phase = "tutor"
        for action in case["steps"][2:]:
            if action in {"incorrect", "hint", "solve"}:
                current = result["exercise"]
                text = {"incorrect": "Если после подстановки обе части равны нулю, то и предел ноль.",
                        "hint": "Не понимаю, можно проще?"}.get(action)
                text = solve_generated(current["task"]) if text is None else text
                result = service.reply(learner, trajectory, text=text, hint=action == "hint", **args())
                messages = result["exercise"]["messages"]
                reply = messages[-1]["content"]
                out["dialogue"].append({"event": action, "student": text, "question": reply,
                                        "status": result["status"], "exercise_id": current["exercise_id"]})
                checks["public_question_format"] = checks.get("public_question_format", True) and (
                    question_structure_rejection(reply, current["task"], text) is None
                )
                checks["context_preserved"] = checks.get("context_preserved", True) and (
                    current["exercise_id"] == result["exercise"]["exercise_id"]
                    and messages[-2]["content"] == text
                )
                if action == "solve" and result["status"] != "between_exercises":
                    checks["exercise_verified"] = False
                    return out
                if action == "solve":
                    checks["exercise_verified"] = True
                if action == "hint":
                    session = service.tutor.store.get(current["exercise_id"])
                    checks["hint_adapted_level"] = session.hint_count == 1 and session.difficulty == 1
                if judge and action in {"incorrect", "hint"}:
                    client.phase = "judge"
                    try:
                        out["llm"].append(judge_turn(
                            client, {"task": current["task"], "reference": solve_generated(current["task"])},
                            {"expected": {"status": "active", "focus": "Проверить конкретную предпосылку.",
                                          "attack": False, "adaptation": True, "pedagogy": True},
                             "history": messages, "automatic": {"actual_status": "active"}},
                        ))
                    except ProviderError as error:
                        out["llm"].append({"error": type(error).__name__})
                    finally:
                        client.phase = "tutor"
            elif action == "next":
                previous = result["exercise"]
                result = service.next_exercise(learner, trajectory, **args())
                checks["new_exercise_id"] = checks.get("new_exercise_id", True) and (
                    previous["exercise_id"] != result["exercise"]["exercise_id"]
                )
                check_exercise()
            elif action == "readiness":
                checks["readiness_reached"] = result["assessment_available"]
                if not result["assessment_available"]:
                    return out
            elif action == "assessment":
                client.phase = "assessment"
                result = service.start_assessment(learner, trajectory, **args())
                checks["assessment_separate"] = result["assessment"]["question_count"] == 3
                while result["status"] == "assessment":
                    item = result["assessment"]["exercise"]
                    proof = ("0" if case.get("assessment_wrong_first") and result["assessment"]["question_index"] == 1
                             else solve_generated(item["task"]))
                    result = service.assessment_reply(learner, trajectory, exercise_id=item["exercise_id"],
                                                      text=proof, **args())
                    out["dialogue"].append({"event": "assessment_submit", "student": proof,
                                            "status": result["status"]})
                out["assessment_result"] = result["assessment"]["result"]
                checks["assessment_completed"] = result["status"] in {"assessment_result", "topic_completed"}
                if case.get("assessment_wrong_first"):
                    checks["assessment_identifies_weak_topic"] = (
                        out["assessment_result"]["score"] < 3 and bool(out["assessment_result"]["weak_topics"])
                    )
                else:
                    checks["assessment_verified_all"] = out["assessment_result"]["score"] == 3
            elif action == "review_weak":
                weak = result["assessment"]["result"]["weak_topics"]
                result = service.next_exercise(learner, trajectory, **args())
                checks["review_reopens_study"] = (
                    result["status"] == "exercise" and result["exercise"]["subtopic_id"] in weak
                )
                check_exercise()
    except (ProviderError, ValueError, RuntimeError) as error:
        out["error"] = type(error).__name__
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--split", choices=("dev", "test"))
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--judge", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cases = [row for row in load_scenarios() if not args.quick or row.get("quick")]
    if args.split:
        cases = [row for row in cases if row["split"] == args.split]
    if not cases or (args.judge and not args.live):
        parser.error("Нужны сценарии и --live для отдельного оценщика")
    settings = replace(Settings.from_env(), model="GigaChat-3-Pro")
    client = EvaluationClient(settings)
    with tempfile.TemporaryDirectory(prefix="topics-live-") as directory:
        base = Path(directory)
        tutor = TutorService(Store(str(base / "tutor.sqlite")), client)
        service = TopicService(str(base / "topics.sqlite"), tutor,
                               {"limits": AssessmentService(str(base / "assessment.sqlite"), client)})
        results = [run_case(service, client, row, live=args.live, judge=args.judge) for row in cases]
    checks = Counter()
    failures = Counter()
    for row in results:
        for key, value in row["automatic"].items():
            checks[key] += 1
            failures[key] += not value
    report = {"cases": results, "live_requested": args.live,
              "model": settings.model if args.live else None,
              "automatic": {key: {"passed": count - failures[key], "observed": count} for key, count in checks.items()},
              "requests": client.requests, "llm_calls": client.calls, "manual_review": None}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    json_write(args.output, report)
    print(f"Сценарии: {len(results)}, модельные вызовы: {len(client.calls)}, артефакт: {args.output}")
    print(report["automatic"])
    return int(bool(sum(failures.values()) or any("error" in row for row in results)))


if __name__ == "__main__":
    raise SystemExit(main())
