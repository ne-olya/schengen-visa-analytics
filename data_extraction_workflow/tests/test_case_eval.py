from unittest import TestCase

from data_extraction_workflow.evaluation.case_eval import evaluate_pairs


class CasePairEvaluationTests(TestCase):
    def test_scores_splits_merges_and_missing_cases_separately(self):
        labels = [
            {"chat_id": 1, "earlier_message_id": 1, "later_message_id": 2, "same_case": True},
            {"chat_id": 1, "earlier_message_id": 3, "later_message_id": 4, "same_case": True},
            {"chat_id": 1, "earlier_message_id": 5, "later_message_id": 6, "same_case": False},
            {"chat_id": 1, "earlier_message_id": 7, "later_message_id": 8, "same_case": False},
        ]
        assignments = {
            (1, mid): {"case_ids": case_ids}
            for mid, case_ids in enumerate(([1], [1], [2], [3], [4], [4], [], [6]), start=1)
        }

        report = evaluate_pairs(labels, assignments)

        self.assertEqual(report["same_case"], {"same_case": 1, "separate_cases": 1})
        self.assertEqual(report["different_cases"], {"same_case": 1, "missing_case": 1})
        self.assertEqual(report["link_metrics"], {
            "tp": 1, "fp": 1, "fn": 1, "gold": 2, "precision": 0.5, "recall": 0.5, "f1": 0.5,
        })
