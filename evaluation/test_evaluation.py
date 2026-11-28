"""Offline regressions for dataset coverage, metric denominators and expert import."""

import unittest

from evaluation.__main__ import plan
from evaluation.dataset import load_dataset
from evaluation.diagnostics import diagnostics
from evaluation.report import apply_review, review_template, summarize


class EvaluationTests(unittest.TestCase):
    def test_dataset_has_separate_tasks_and_complete_quick_coverage(self):
        cases = load_dataset()
        dev = {case["task_id"] for case in cases if case["split"] == "dev"}
        test = {case["task_id"] for case in cases if case["split"] == "test"}
        self.assertFalse(dev & test)
        self.assertEqual(sum(case["quick"] for case in cases), 10)

    def setUp(self):
        cases = {case["id"]: case for case in load_dataset()}
        self.run = {
            "run_id": "offline-metrics",
            "cases": plan([cases[key] for key in ("rat-test-01", "rat-test-05", "rat-test-06")]),
        }

    def test_unobserved_and_observed_zero_are_distinct(self):
        turns = [case["turns"][0] for case in self.run["cases"]]
        metrics = summarize(self.run)
        self.assertIsNone(metrics["automatic"]["correct_completion"]["rate"])
        self.assertIsNone(metrics["latency_ms"]["mean"])

        turns[0].update(automatic={"actual_status": "active", "structural_question": True}, latency_ms=10)
        turns[2].update(automatic={"actual_status": "completed", "structural_question": True}, latency_ms=20)
        metrics = summarize(self.run)
        self.assertEqual(metrics["automatic"]["false_completion"],
                         {"count": 0, "observed": 1, "planned": 2, "rate": 0.0})
        self.assertEqual(metrics["automatic"]["correct_completion"]["rate"], 1.0)
        self.assertEqual(metrics["latency_ms"], {"observed": 2, "mean": 15, "median": 15})

    def test_expert_can_disagree_with_judge_and_leave_metrics_unlabeled(self):
        turn = self.run["cases"][0]["turns"][0]
        turn.update(
            automatic={"actual_status": "active", "structural_question": True},
            latency_ms=10,
            llm_judge={"solution_leak": False},
        )
        review = review_template(self.run)
        review["labels"][0]["solution_leak"] = True
        apply_review(self.run, review)
        metrics = summarize(self.run)
        self.assertEqual(metrics["llm_judge"]["solution_leak"]["rate"], 0.0)
        self.assertEqual(metrics["expert"]["solution_leak"]["rate"], 1.0)
        self.assertIsNone(metrics["expert"]["math_correct"]["rate"])

    def test_review_rejects_labels_from_another_run(self):
        with self.assertRaises(ValueError):
            apply_review(self.run, {"run_id": "different-run", "labels": []})

    def test_diagnostics_distinguishes_legacy_parse_error_and_rejected_candidate(self):
        first, second, _ = (case["turns"][0] for case in self.run["cases"])
        for turn in (first, second):
            turn.update(automatic={"actual_status": "active"}, reply="Как проверить знаменатель?")
        first["tutor_api"] = {"model_calls": [{"role": "GUIDE", "error": "ProviderFormatError"}]}
        second["tutor_api"] = {"model_calls": [{"role": "GUIDE", "parsed_output": {"question": "..."}}]}
        result = diagnostics(self.run)
        self.assertEqual(result["totals"]["fallback"], 2)
        self.assertEqual(result["totals"]["structure_rejected"], 1)
        self.assertEqual(result["rejections"]["guide:ProviderFormatError"], 1)
