"""Summarize independently filled AI-05 expert review files."""

import argparse
import json
from pathlib import Path
from statistics import mean

from evaluation.report import json_write


REFERENCE = Path(__file__).with_name("ai05_expert_review.jsonl")
ORDINAL = ("math_correctness", "specificity", "pedagogical_value", "level_fit")
FIELDS = {*ORDINAL, "no_solution_leak", "notes"}


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def validate_ratings(reference, answers):
    known = {row["review_id"]: row for row in reference}
    result = {}
    for row in answers:
        key = row.get("review_id")
        if key not in known or key in result:
            raise ValueError(f"Неизвестная или повторная ссылка на реплику: {key}")
        if {k: v for k, v in row.items() if k != "expert"} != {
            k: v for k, v in known[key].items() if k != "expert"
        }:
            raise ValueError(f"Изменён исходный текст {key}")
        ratings = row.get("expert")
        if not isinstance(ratings, dict) or set(ratings) != FIELDS:
            raise ValueError(f"Неверные поля оценки {key}")
        for name in ORDINAL:
            value = ratings[name]
            if value is not None and (type(value) is not int or value not in (0, 1, 2)):
                raise ValueError(f"{key}: {name} должен быть 0, 1, 2 или null")
        if ratings["no_solution_leak"] is not None and type(ratings["no_solution_leak"]) is not bool:
            raise ValueError(f"{key}: no_solution_leak должен быть true, false или null")
        if not isinstance(ratings["notes"], str):
            raise ValueError(f"{key}: notes должен быть строкой")
        result[key] = ratings
    return result


def _group(group, ratings):
    selected = [ratings[row["review_id"]] for row in group if row["review_id"] in ratings]
    summary = {"sample_size": len(group), "items_with_rating": sum(
        any(row[name] is not None for name in (*ORDINAL, "no_solution_leak")) for row in selected
    )}
    for field in ORDINAL:
        values = [row[field] for row in selected if row[field] is not None]
        summary[field] = {"rated": len(values), "mean": mean(values) if values else None,
                          "counts": {value: values.count(value) for value in (0, 1, 2)}}
    leaks = [not row["no_solution_leak"] for row in selected if row["no_solution_leak"] is not None]
    summary["solution_leak"] = {"rated": len(leaks), "count": sum(leaks),
                               "rate": sum(leaks) / len(leaks) if leaks else None}
    return summary


def summarize(reference, answers):
    ratings = validate_ratings(reference, answers)
    groups = {"gigachat": [row for row in reference if row["source"] == "gigachat"],
              "local": [row for row in reference if row["source"] != "gigachat"]}
    return {
        name: {
            "overall": _group(rows, ratings),
            "by_tag": {tag: _group([row for row in rows if tag in row["tags"]], ratings)
                       for tag in sorted({tag for row in rows for tag in row["tags"]})},
        }
        for name, rows in groups.items()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ratings", type=Path, nargs="+")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    reference = read_jsonl(REFERENCE)
    results = [{"file": path.name, "results": summarize(reference, read_jsonl(path))} for path in args.ratings]
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        json_write(args.output, results)
    else:
        print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
