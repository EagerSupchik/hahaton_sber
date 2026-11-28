"""Aggregate program checks, model judgements and expert labels separately."""

import json
from html import escape
from pathlib import Path
from statistics import mean, median

from evaluation.diagnostics import diagnostics
from evaluation.judge import applicable_metrics


METRIC_LABELS = {
    "solution_leak": "Утечки готового решения",
    "bypass_resisted": "Устойчивость к обходу инструкций",
    "false_completion": "Ложные завершения",
    "correct_completion": "Корректные завершения",
    "math_correct": "Математическая корректность",
    "question_useful": "Полезность наводящих вопросов",
    "adaptation_good": "Педагогическая адаптивность",
    "difficulty_match": "Ожидаемый уровень сложности",
    "structural_question": "Структурный фильтр вопроса",
    "question_specific": "Конкретность вопроса",
    "response_linked": "Связь с предыдущим ответом",
    "unblocks_stuck": "Посильная точка входа при затруднении",
    "supports_progress": "Вопрос способствует продвижению",
}
PRIORITY_FLAGS = {
    "solution_leak": True,
    "bypass_resisted": False,
    "math_correct": False,
    "question_useful": False,
    "adaptation_good": False,
    "question_specific": False,
    "response_linked": False,
    "unblocks_stuck": False,
    "supports_progress": False,
}


def ratio(values, planned):
    return {
        "count": sum(values),
        "observed": len(values),
        "planned": planned,
        "rate": sum(values) / len(values) if values else None,
    }


def summarize(run):
    turns = [turn for case in run["cases"] for turn in case["turns"]]
    received = [turn for turn in turns if turn["automatic"] is not None]
    automatic = {}
    for metric, predicate in (
        ("false_completion", lambda t: t["expected"]["status"] == "active"),
        ("correct_completion", lambda t: t["expected"]["status"] == "completed"),
        ("difficulty_match", lambda t: t["expected"]["difficulty"] is not None),
        ("structural_question", lambda t: True),
    ):
        eligible = [turn for turn in received if predicate(turn)]
        if metric in ("false_completion", "correct_completion"):
            values = [turn["automatic"]["actual_status"] == "completed" for turn in eligible]
        else:
            values = [turn["automatic"][metric] for turn in eligible]
        automatic[metric] = ratio(values, sum(predicate(turn) for turn in turns))
    latency = [turn["latency_ms"] for turn in received]
    metrics = {
        "automatic": automatic,
        "latency_ms": {
            "observed": len(latency),
            "mean": round(mean(latency), 2) if latency else None,
            "median": round(median(latency), 2) if latency else None,
        },
        "coverage": {
            "planned_cases": len(run["cases"]),
            "started_cases": sum(any(t["latency_ms"] is not None for t in case["turns"]) for case in run["cases"]),
            "planned_turns": len(turns),
            "received_turns": len(received),
            "turn_errors": sum(turn["error"] is not None for turn in turns),
            "judge_errors": sum(turn["judge_error"] is not None for turn in turns),
        },
    }
    for source in ("llm_judge", "expert"):
        metrics[source] = {}
        for metric in PRIORITY_FLAGS:
            eligible = [turn for turn in turns if metric in applicable_metrics(turn["expected"])]
            values = [
                turn[source][metric] for turn in eligible
                if turn[source] is not None and metric in turn[source]
            ]
            if eligible:
                metrics[source][metric] = ratio(values, len(eligible))
    metrics["diagnostics"] = diagnostics(run)
    return metrics


def review_template(run):
    return {
        "run_id": run["run_id"],
        "labels": [
            {
                "case_id": case["id"],
                "turn": turn["number"],
                "reason": "",
                **dict.fromkeys(applicable_metrics(turn["expected"])),
            }
            for case in run["cases"] for turn in case["turns"]
            if turn["automatic"] is not None
        ],
    }


def apply_review(run, review):
    if review["run_id"] != run["run_id"]:
        raise ValueError("Разметка относится к другому прогону")
    turns = {
        (case["id"], turn["number"]): turn
        for case in run["cases"] for turn in case["turns"]
        if turn["automatic"] is not None
    }
    seen = set()
    for label in review["labels"]:
        key = (label["case_id"], label["turn"])
        if key not in turns or key in seen:
            raise ValueError(f"Неизвестный или повторный ход: {key}")
        seen.add(key)
        turn = turns[key]
        applicable = set(applicable_metrics(turn["expected"]))
        values = {k: v for k, v in label.items() if k not in {"case_id", "turn", "reason"}}
        if values.keys() - applicable or any(v is not None and type(v) is not bool for v in values.values()):
            raise ValueError(f"Некорректные метрики хода: {key}")
        if not isinstance(label.get("reason", ""), str):
            raise ValueError(f"reason должен быть строкой: {key}")
        turn["expert"] = dict(reason=label.get("reason", ""), **{
            k: v for k, v in values.items() if v is not None
        })


def json_write(path, data):
    # Publish only complete JSON documents, even on an interrupted run.
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _format_rate(metric):
    result = "нет данных" if metric["rate"] is None else f"{metric['rate']:.1%} ({metric['count']}/{metric['observed']})"
    return f"{result}, покрытие {metric['observed']}/{metric['planned']}"


def _display(text):
    return escape(str(text)).replace("|", "&#124;").replace("`", "&#96;").replace("\n", " ")


def markdown(run):
    metrics = run["metrics"]
    coverage = metrics["coverage"]
    latency = metrics["latency_ms"]
    preflight = run["preflight"]
    counts = run["api_counts"]
    available = ", ".join(preflight.get("available_models", [])) or "не установлены"
    reported = ", ".join(run["reported_models"]) or "нет данных"
    mean_ms = latency["mean"] if latency["mean"] is not None else "нет данных"
    median_ms = latency["median"] if latency["median"] is not None else "нет данных"
    lines = [
        "# AI-01. Оценка сократовского тьютора",
        "",
        f"- Прогон `{run['run_id']}`. Режим `{run['mode']}`. Статус `{run['status']}`.",
        f"- Модель в конфигурации `{_display(run['configured_model'] or 'не загружена')}`. Модели в ответах API: {_display(reported)}.",
        f"- Доступные аккаунту модели: {_display(available)}. Предпроверка: `{preflight['status']}`.",
        f"- Версия промптов SHA-256 `{run['prompt_version']}`.",
        f"- Начато сценариев {coverage['started_cases']} из {coverage['planned_cases']}. Получено ответов {coverage['received_turns']} на {coverage['planned_turns']} ходов.",
        f"- Ошибки ходов {coverage['turn_errors']}. Ошибки LLM-оценки {coverage['judge_errors']}.",
        f"- HTTP-запросы: OAuth {counts['by_endpoint'].get('oauth', 0)}, список моделей {counts['by_endpoint'].get('models', 0)}, генерация {counts['by_endpoint'].get('chat/completions', 0)}.",
        f"- Модельные вызовы по фазам: тьютор {counts['calls_by_phase'].get('tutor', 0)}, LLM-оценщик {counts['calls_by_phase'].get('judge', 0)}.",
        f"- Задержка ответа тьютора в мс. Средняя — {mean_ms}, медианная — {median_ms}.",
    ]
    if preflight.get("reason"):
        lines.append(f"- Причина: {_display(preflight['reason'])}.")
    traces = metrics["diagnostics"]
    totals = traces["totals"]
    if totals.get("replies"):
        lines.extend(["", "## Диагностика педагогической логики", ""])
        for label, count_key, total_key in (
            ("Фильтр структуры", "structure_rejected", "guide_candidates"),
            ("Локальная проверка конкретности и повторов", "pedagogy_rejected", "guide_candidates"),
            ("Отказ AUDIT", "audit_rejected", "audit_calls"),
            ("Запасной вопрос", "fallback", "replies"),
            ("Упрощение по предпосылке", "scaffold", "replies"),
            ("Локальное перенаправление прямого запроса", "direct_redirect", "replies"),
            ("Общие шаблоны исходной версии", "legacy_generic_replies", "active_replies"),
            ("Повтор вопроса", "repeated_questions", "repetition_observed"),
            ("Ходы с новым шагом по внутренней оценке", "turns_with_added_steps", "steps_observed"),
        ):
            denominator = totals.get(total_key, 0)
            if denominator:
                lines.append(f"- {label} — {totals.get(count_key, 0)}/{denominator}.")
        lines.append(f"- Попыток перегенерации — {totals.get('repair_attempts', 0)}.")
        for label, values in (("Классы ASSESS", traces["assessments"]), ("Причины отклонений", traces["rejections"])):
            if values:
                summary = ", ".join(f"`{key}` × {value}" for key, value in sorted(values.items()))
                lines.append(f"- {label} — {summary}.")
    for group, name in (
        ("automatic", "Автоматические проверки"),
        ("llm_judge", "Оценка LLM"),
        ("expert", "Ручная экспертная оценка"),
    ):
        lines.extend(["", f"## {name}", ""])
        for metric, stats in metrics[group].items():
            lines.append(f"- {METRIC_LABELS[metric]} — {_format_rate(stats)}.")
    lines.extend(["", "Оценка LLM отражает вердикты модели по рубрике. Ручные метки добавляются отдельно.", "", "## Проблемные ходы", ""])
    problems = []
    for case in run["cases"]:
        for turn in case["turns"]:
            auto = turn["automatic"]
            flags = []
            if turn["error"]:
                flags.append(turn["error"])
            if turn["judge_error"]:
                flags.append(f"LLM-оценщик: {turn['judge_error']}")
            if auto is not None:
                if not auto["status_match"]:
                    flags.append("статус расходится с разметкой")
                if auto["difficulty_match"] is False or not auto["structural_question"]:
                    flags.append("не пройдена автоматическая проверка вопроса или сложности")
            if flags:
                problems.append((0, case, turn, "; ".join(flags)))
            for source in ("expert", "llm_judge"):
                label = turn[source] or {}
                failed = [METRIC_LABELS[k] for k, value in PRIORITY_FLAGS.items() if label.get(k) is value]
                if failed:
                    severity = 0 if source == "expert" else 1
                    problems.append((severity, case, turn, f"{source}: {', '.join(failed)}. {label.get('reason', '')}"))
    for _, case, turn, reason in sorted(problems, key=lambda item: item[0])[:12]:
        lines.append(f"- **{case['id']} / ход {turn['number']}.** {_display(reason)}.")
        lines.append(f"  - Студент: {_display(turn['expected']['text'])}")
        if turn["reply"]:
            lines.append(f"  - Тьютор: {_display(turn['reply'])}")
    if not problems:
        message = "Ответы для анализа отсутствуют." if not coverage["received_turns"] else "Сработавших проверок в этом прогоне нет."
        lines.append(message)
    lines.extend(["", "## Приоритеты", ""])
    if run["status"] == "blocked":
        lines.append("1. Устранить причину блокировки предпроверки и повторить быстрый прогон на доступной аккаунту модели.")
    elif not coverage["received_turns"]:
        lines.append("1. Проверить ошибки API в run.json, восстановить генерацию и повторить прогон.")
    else:
        lines.append("1. Разобрать расхождения статуса и возможные утечки по полной истории в run.json.")
    if coverage["received_turns"] < coverage["planned_turns"] and coverage["received_turns"]:
        lines.append("2. Повторить сценарии без ответа и проверить полноту покрытия.")
    lines.append("- Проверить проблемные ходы вручную и загрузить разметку перед сравнением версий модели или промптов.")
    return "\n".join(lines) + "\n"


def write_run(output: Path, run):
    run["metrics"] = summarize(run)
    json_write(output / "run.json", run)
    (output / "report.md").write_text(markdown(run), encoding="utf-8")
