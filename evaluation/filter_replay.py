"""Replay a recorded AI-02 run through the revised local question filter."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from app.pedagogy import prepare_question, question_structure_rejection


AI02_NOTATION = re.compile(r"[=<>≈≠≤≥√∫∑^`$\\.!;:+*/×÷−→|{}\[\]]")


def replay(record):
    rows = []
    for case in record["cases"]:
        for turn in case["turns"]:
            task = case["task"]
            student = turn["expected"]["text"]
            for position, call in enumerate(turn.get("tutor_api", {}).get("model_calls", []), start=1):
                if call["role"] != "GUIDE":
                    continue
                question = (call.get("parsed_output") or {}).get("question")
                if not isinstance(question, str) or not AI02_NOTATION.search(question):
                    continue
                cleaned = prepare_question(question)
                rows.append({
                    "case": case["id"], "turn": turn["number"], "call": position,
                    "candidate": question, "normalized": cleaned,
                    "local_rejection": question_structure_rejection(cleaned, task, student),
                })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    args = parser.parse_args()
    report = json.loads(args.baseline.read_text(encoding="utf-8"))
    candidates = replay(report)
    counts = Counter(row["local_rejection"] or "eligible_for_audit" for row in candidates)
    print(json.dumps({"counts": dict(counts), "candidates": candidates}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
