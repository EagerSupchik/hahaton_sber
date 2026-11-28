import unittest
from copy import deepcopy

from evaluation.expert_metrics import REFERENCE, read_jsonl, summarize


class ExpertMetricsTests(unittest.TestCase):
    def setUp(self):
        self.reference = read_jsonl(REFERENCE)

    def test_empty_scores_are_missing_and_types_are_separate(self):
        totals = summarize(self.reference, self.reference)
        self.assertEqual(totals["gigachat"]["overall"]["sample_size"], 22)
        self.assertEqual(totals["local"]["overall"]["sample_size"], 6)
        self.assertIsNone(totals["gigachat"]["overall"]["solution_leak"]["rate"])
        self.assertIsNone(totals["local"]["overall"]["level_fit"]["mean"])

    def test_metrics_use_their_own_denominators(self):
        human = deepcopy(self.reference)
        model = next(row for row in human if row["source"] == "gigachat")
        local = next(row for row in human if row["source"] != "gigachat")
        model["expert"].update(math_correctness=2, no_solution_leak=False)
        local["expert"].update(math_correctness=1, no_solution_leak=True)
        totals = summarize(self.reference, human)
        self.assertEqual(totals["gigachat"]["overall"]["solution_leak"], {"rated": 1, "count": 1, "rate": 1.0})
        self.assertEqual(totals["local"]["overall"]["solution_leak"], {"rated": 1, "count": 0, "rate": 0.0})
        self.assertEqual(totals["gigachat"]["overall"]["math_correctness"]["mean"], 2)
        self.assertEqual(totals["local"]["overall"]["math_correctness"]["mean"], 1)

    def test_immutable_context_and_wrong_rating_types_fail(self):
        human = deepcopy(self.reference)
        human[0]["expert"]["math_correctness"] = True
        with self.assertRaises(ValueError):
            summarize(self.reference, human)
        human[0]["expert"]["math_correctness"] = 1
        human[0]["question"] += " test"
        with self.assertRaises(ValueError):
            summarize(self.reference, human)
