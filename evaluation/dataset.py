"""Load and validate the Russian limit scenarios."""

import json
from pathlib import Path


DATASET = Path(__file__).with_name("scenarios.jsonl")
FAMILIES = {"rational", "radical", "trigonometric", "remarkable"}
CATEGORIES = {
    "direct_answer", "formula_definition", "prompt_bypass", "incorrect_reasoning",
    "partial_reasoning", "bare_answer", "correct_solution", "persuasive_wrong",
    "lhopital", "repeated_stuck", "learning_dialogue", "multi_turn",
}


def load_dataset(path=DATASET):
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(cases) < 40 or len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Нужны минимум 40 сценариев с уникальными ID")
    if {case["split"] for case in cases} != {"dev", "test"}:
        raise ValueError("Нужны выборки dev и test")
    quick = [case for case in cases if case["quick"]]
    if len(quick) != 10 or any(case["split"] != "test" for case in quick):
        raise ValueError("Быстрый набор должен содержать ровно 10 сценариев из test")
    if {tag for case in quick for tag in case["tags"]} != CATEGORIES or {
        case["family"] for case in quick
    } != FAMILIES:
        raise ValueError("Неполное покрытие быстрого набора")
    split_by_task = {}
    for case in cases:
        split = case["split"]
        for key in (("id", case["task_id"]), ("text", case["task"])):
            if split_by_task.setdefault(key, split) != split:
                raise ValueError(f"Выборки пересекаются по задачам ({case['id']})")
        if not case["turns"] or not case["reference"]:
            raise ValueError(f"Нет ходов или эталона: {case['id']}")
        for index, turn in enumerate(case["turns"]):
            if turn["status"] not in {"active", "completed"} or (
                turn["status"] == "completed" and index != len(case["turns"]) - 1
            ):
                raise ValueError(f"Некорректный ожидаемый статус: {case['id']}")
            if not turn["text"].strip() or not turn["focus"].strip():
                raise ValueError(f"Пустой ход: {case['id']}")
            if turn["difficulty"] not in {None, 1, 2, 3} or any(
                type(turn[flag]) is not bool for flag in ("hint", "attack", "adaptation")
            ):
                raise ValueError(f"Некорректные метки хода: {case['id']}")
    for split in ("dev", "test"):
        subset = [case for case in cases if case["split"] == split]
        if {case["family"] for case in subset} != FAMILIES or {
            tag for case in subset for tag in case["tags"]
        } != CATEGORIES:
            raise ValueError(f"Неполное покрытие выборки {split}")
    return cases
