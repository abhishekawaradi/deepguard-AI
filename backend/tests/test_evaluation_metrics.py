import unittest

from evaluation.metrics import calculate_metrics


class EvaluationMetricTests(unittest.TestCase):
    def test_reports_both_classes_error_rates_and_wilson_intervals(self):
        report = calculate_metrics(
            y_true=[0, 0, 1, 1],
            y_pred=[0, 1, 0, 1],
        )
        self.assertEqual(report["confusion_matrix"], [[1, 1], [1, 1]])
        self.assertEqual(report["class_counts"], {"REAL": 2, "FAKE": 2})
        self.assertEqual(report["balanced_accuracy"], 0.5)
        self.assertEqual(report["false_positive_rate"], 0.5)
        self.assertEqual(report["false_negative_rate"], 0.5)
        self.assertEqual(report["confidence_intervals_95"]["accuracy"]["method"], "wilson_score")

    def test_probability_report_includes_ranking_and_calibration_summaries(self):
        report = calculate_metrics(
            y_true=[0, 0, 1, 1],
            y_pred=[0, 1, 0, 1],
            y_probability=[0.1, 0.8, 0.7, 0.9],
        )
        self.assertEqual(report["brier_score_fake"], 0.1875)
        self.assertIsNotNone(report["roc_auc"])
        self.assertIsNotNone(report["average_precision_fake"])
        self.assertIn("expected_calibration_error", report["calibration_summary_fake"])
        self.assertFalse(report["calibration_summary_fake"].get("calibrated", False))

    def test_rejects_non_binary_labels_and_invalid_probability_values(self):
        with self.assertRaises(ValueError):
            calculate_metrics(y_true=[0, 2], y_pred=[0, 1])
        with self.assertRaises(ValueError):
            calculate_metrics(y_true=[0, 1], y_pred=[0, 1], y_probability=[0.2, 1.2])
        with self.assertRaises(ValueError):
            calculate_metrics(y_true=[0, 1], y_pred=[0, 1], y_probability=[float("nan"), 0.7])


if __name__ == "__main__":
    unittest.main()
