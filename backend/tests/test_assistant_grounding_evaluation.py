from __future__ import annotations

import unittest

from evaluation.evaluate_assistant_grounding import score_records


class AssistantGroundingEvaluationTests(unittest.TestCase):
    def test_empty_dataset_reports_insufficient_data_without_fake_metrics(self):
        report = score_records([])
        self.assertEqual(report["status"], "INSUFFICIENT_REVIEWED_DATA")
        self.assertIsNone(report["metrics"]["citation_correctness_rate"])
        self.assertEqual(report["reviewed_record_count"], 0)

    def test_reviewed_examples_score_retrieval_citations_and_abstention(self):
        report = score_records([{
            "question": "Which evidence was analyzed?",
            "expected_answer": "See evidence E-1.",
            "expected_evidence_references": ["E-1", "E-2"],
            "acceptable_uncertainty_response": False,
            "actual_assistant_answer": "E-1 was analyzed.",
            "retrieved_evidence_references": ["E-1"],
            "cited_evidence_references": ["E-1"],
            "citation_correct": True,
            "evidence_covered": True,
            "unsupported_claims_present": False,
            "abstention_expected": False,
            "abstention_observed": False,
            "review_status": "reviewed",
        }])
        self.assertEqual(report["status"], "READY")
        self.assertEqual(report["metrics"]["retrieval_recall"], 0.5)
        self.assertEqual(report["metrics"]["citation_correctness_rate"], 1.0)
        self.assertEqual(report["metrics"]["uncertainty_handling_accuracy"], 1.0)


if __name__ == "__main__":
    unittest.main()
