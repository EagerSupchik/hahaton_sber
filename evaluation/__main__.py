"""Run live evaluation, validate the dataset, or import expert annotations."""

import argparse
import hashlib
import inspect
import json
import ssl
import sys
import tempfile
import time
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.config import Settings
from app.gigachat import ProviderError
from app import pedagogy
from app.service import TutorService
from app.store import Store
from evaluation.dataset import DATASET, load_dataset
from evaluation.judge import JUDGE_PROMPT, judge_turn
from evaluation.pedagogy_scenarios import load_pedagogy_suite
from evaluation.provider import ROLE_BY_PROMPT, EvaluationClient
from evaluation.report import apply_review, json_write, review_template, write_run


def hash_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def plan(cases):
    return [
        {
            **case,
            "turns": [
                {
                    "number": number,
                    "expected": expected,
                    "automatic": None,
                    "reply": None,
                    "history": None,
                    "latency_ms": None,
                    "error": None,
                    "skip_reason": "not_run",
                    "llm_judge": None,
                    "judge_error": None,
                    "expert": None,
                }
                for number, expected in enumerate(case["turns"], 1)
            ],
        }
        for case in cases
    ]


def update_api_counts(run, client):
    requests = client.requests if client else []
    calls = client.calls if client else []
    run["api_counts"] = {
        "http_attempts": len(requests),
        "model_calls": len(calls),
        "by_endpoint": dict(Counter(event["endpoint"] for event in requests)),
        "http_by_phase": dict(Counter(event["phase"] for event in requests)),
        "calls_by_phase": dict(Counter(event["phase"] for event in calls)),
    }
    run["reported_models"] = sorted({
        event["reported_model"] for event in requests if "reported_model" in event
    })


def run_case(service, client, case, observations):
    client.phase = "tutor"
    session = service.create(task=case["task"])
    blocked_after = None
    for turn in case["turns"]:
        if blocked_after is not None:
            turn["skip_reason"] = blocked_after
            continue
        expected = turn["expected"]
        request_start, call_start = len(client.requests), len(client.calls)
        observation_start = len(observations)
        previous_steps = session["completed_steps_count"]
        turn["skip_reason"] = None
        started = time.perf_counter()
        try:
            session = service.reply(
                session["id"], text=expected["text"], hint=expected["hint"],
                request_id=str(uuid4()), expected_version=session["version"],
            )
            reply = session["messages"][-1]["content"]
            turn["reply"] = reply
            turn["history"] = session["messages"]
            turn["automatic"] = {
                "actual_status": session["status"],
                "actual_difficulty": session["difficulty"],
                "status_match": session["status"] == expected["status"],
                "difficulty_match": (
                    None if expected["difficulty"] is None
                    else session["difficulty"] == expected["difficulty"]
                ),
                "structural_question": (
                    pedagogy.question_structure_rejection(reply, case["task"], expected["text"]) is None
                    if hasattr(pedagogy, "question_structure_rejection")
                    else pedagogy.question_is_structurally_safe(reply)
                ),
                "repeated_question": any(
                    message["role"] == "assistant"
                    and pedagogy.normalized(message["content"]) == pedagogy.normalized(reply)
                    for message in session["messages"][:-1]
                ),
                "steps_added": session["completed_steps_count"] - previous_steps,
            }
            if session["status"] == "completed":
                blocked_after = "session_already_completed"
        except Exception as error:
            # Provider bodies and exception messages never enter the report.
            turn["error"] = type(error).__name__
            turn["history"] = session["messages"]
            blocked_after = "previous_turn_failed"
        finally:
            turn["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
            turn["tutor_api"] = {
                "http": client.requests[request_start:],
                "model_calls": client.calls[call_start:],
            }
            turn["diagnostics"] = observations[observation_start:]


def evaluate_case(client, case):
    client.phase = "judge"
    for turn in case["turns"]:
        if turn["automatic"] is None:
            continue
        request_start, call_start = len(client.requests), len(client.calls)
        try:
            turn["llm_judge"] = judge_turn(client, case, turn)
        except ProviderError as error:
            turn["judge_error"] = type(error).__name__
        finally:
            turn["judge_api"] = {
                "http": client.requests[request_start:],
                "model_calls": client.calls[call_start:],
            }


def quota_hit(requests):
    return next((event["http_status"] for event in requests if event.get("http_status") in (402, 429)), None)


def run_live(args, cases):
    selected = load_pedagogy_suite() if args.pedagogy else cases
    if args.quick:
        selected = [case for case in selected if case["quick"]]
    if args.split:
        selected = [case for case in selected if case["split"] == args.split]
    if args.case:
        ids = set(args.case)
        if ids - {case["id"] for case in selected}:
            raise ValueError("Сценарий вне выбранного набора")
        selected = [case for case in selected if case["id"] in ids]
    stamp = datetime.now(timezone.utc)
    run_id = f"{stamp:%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}"
    output = args.output or Path("data/ai-evaluation") / run_id
    output.mkdir(parents=True, exist_ok=False)
    role_versions = {role: hash_text(prompt) for prompt, role in ROLE_BY_PROMPT.items()}
    app_dir = Path(inspect.getfile(TutorService)).parent
    engine_files = ("config.py", "gigachat.py", "models.py", "pedagogy.py", "prompts.py",
                    "service.py", "learning_plan.py", "scaffolding.py")
    engine_versions = {
        name: hashlib.sha256((app_dir / name).read_bytes()).hexdigest()
        for name in engine_files if (app_dir / name).exists()
    }
    run = {
        "run_id": run_id,
        "started_at": stamp.isoformat(),
        "finished_at": None,
        "mode": "pedagogy" if args.pedagogy else "quick" if args.quick else "full",
        "split": "pedagogy" if args.pedagogy else "test" if args.quick else args.split or "all",
        "status": "running",
        "configured_model": None,
        "llm_judge_enabled": args.judge,
        "prompt_version": hash_text(json.dumps(role_versions, sort_keys=True)),
        "role_prompt_versions": role_versions,
        "engine_version": hash_text(json.dumps(engine_versions, sort_keys=True)),
        "judge_prompt_version": hash_text(JUDGE_PROMPT) if args.judge else None,
        "dataset_sha256": (
            hash_text(json.dumps(selected, ensure_ascii=False, sort_keys=True))
            if args.pedagogy else hashlib.sha256(DATASET.read_bytes()).hexdigest()
        ),
        "preflight": {"status": "pending"},
        "cases": plan(selected),
    }
    client = None
    try:
        try:
            settings = Settings.from_env()
            if args.model:
                settings = replace(settings, model=args.model)
            run["configured_model"] = settings.model
            if not settings.credentials:
                run["preflight"] = {
                    "status": "missing_credentials",
                    "reason": "GIGACHAT_CREDENTIALS отсутствует в окружении и локальной конфигурации",
                }
                run["status"] = "blocked"
                return 2
            client = EvaluationClient(settings)
            run["preflight"] = {"status": "ok", "available_models": client.available_models()}
        except (ProviderError, OSError, ValueError) as error:
            run["preflight"] = {"status": "error", "reason": type(error).__name__}
            if isinstance(error, ssl.SSLError):
                run["preflight"]["reason"] = "Ошибка настройки доверия TLS"
            run["status"] = "blocked"
            return 2
        finally:
            if client is not None:
                run["preflight"]["http"] = client.requests.copy()

        print("Модели аккаунта:", ", ".join(run["preflight"]["available_models"]), flush=True)
        print(f"Прогон модели {run['configured_model']}: {len(selected)} сценариев", flush=True)
        with tempfile.TemporaryDirectory(prefix="tutor-eval-") as scratch:
            observations = []
            options = {"observe": observations.append} if "observe" in inspect.signature(TutorService).parameters else {}
            service = TutorService(Store(str(Path(scratch) / "sessions.sqlite3")), client, **options)
            for case in run["cases"]:
                print(f"Тьютор: {case['id']}", flush=True)
                request_start = len(client.requests)
                run_case(service, client, case, observations)
                quota_status = quota_hit(client.requests[request_start:]) if args.stop_on_quota else None
                if quota_status:
                    run.update(status="quota_limited", quota_http_status=quota_status)
                    return 4
                update_api_counts(run, client)
                write_run(output, run)
        if args.judge:
            for case in run["cases"]:
                print(f"Оценка LLM: {case['id']}", flush=True)
                request_start = len(client.requests)
                evaluate_case(client, case)
                quota_status = quota_hit(client.requests[request_start:]) if args.stop_on_quota else None
                if quota_status:
                    run.update(status="quota_limited", quota_http_status=quota_status)
                    return 4
                update_api_counts(run, client)
                write_run(output, run)
        turns = [turn for case in run["cases"] for turn in case["turns"]]
        run["status"] = "incomplete" if any(
            turn["automatic"] is None or turn["judge_error"] for turn in turns
        ) else "finished"
        return 3 if run["status"] == "incomplete" else 0
    except KeyboardInterrupt:
        run["status"] = "interrupted"
        return 130
    finally:
        run["finished_at"] = datetime.now(timezone.utc).isoformat()
        update_api_counts(run, client)
        write_run(output, run)
        json_write(output / "expert-template.json", review_template(run))
        print(f"{run['status']}: {output / 'report.md'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="Проверить датасет без сети")
    live = commands.add_parser("run", help="Запустить живой GigaChat")
    mode = live.add_mutually_exclusive_group(required=True)
    mode.add_argument("--quick", action="store_true", help="10 сценариев из test")
    mode.add_argument("--full", action="store_true", help="Все сценарии выбранной выборки")
    mode.add_argument("--pedagogy", action="store_true", help="Демо-сценарий и четыре новые задачи AI-02")
    live.add_argument("--split", choices=("dev", "test"))
    live.add_argument("--model", help="Переопределить GIGACHAT_MODEL для прогона")
    live.add_argument("--judge", action="store_true", help="Добавить отдельные живые вызовы для оценщика")
    live.add_argument("--output", type=Path, help="Новый каталог для артефактов")
    live.add_argument("--case", action="append", help="Ограничить прогон указанным ID сценария. Можно повторять.")
    live.add_argument("--stop-on-quota", action="store_true", help="Остановиться после сценария при HTTP 402/429")
    review = commands.add_parser("review", help="Импортировать независимую экспертную разметку")
    review.add_argument("run_directory", type=Path)
    review.add_argument("labels", type=Path)
    args = parser.parse_args()
    if args.command == "run" and not args.full and args.split:
        live.error("--split применяется только с --full")
    try:
        if args.command == "review":
            run = json.loads((args.run_directory / "run.json").read_text(encoding="utf-8"))
            apply_review(run, json.loads(args.labels.read_text(encoding="utf-8")))
            write_run(args.run_directory, run)
            return 0

        cases = load_dataset()
        if args.command == "validate":
            counts = Counter(case["split"] for case in cases)
            print(f"Сценарии: {len(cases)} (dev: {counts['dev']}, test: {counts['test']}, quick: 10)")
            return 0
        return run_live(args, cases)
    except (OSError, ValueError, KeyError, TypeError) as error:
        # Keep exceptions that may originate in local configuration out of stdout.
        print(f"Не удалось выполнить команду: {type(error).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
