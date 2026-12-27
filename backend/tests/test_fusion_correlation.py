import unittest

from ai_engine.fusion.fusion_engine import fuse_results


class FusionCorrelationTests(unittest.TestCase):
    def test_scores_are_preserved_without_joint_score(self):
        result = fuse_results(
            image={"risk_score": 91.0, "risk_level": "HIGH", "ai_classification": {"fake_probability": 0.91}},
            audio={"risk_score": 8.0, "risk_level": "LOW", "ai_classification": {"fake_probability": 0.08}},
        )
        self.assertIsNone(result["combined_suspicion_score"])
        self.assertEqual(result["calibration_status"], "INSUFFICIENT_DATA")
        self.assertIsNone(result["calibrated_probability"])
        self.assertEqual(result["overall_assessment"], "NO_CROSS_MODAL_CORRELATION_IDENTIFIED")
        image, audio = result["modality_results"]
        self.assertEqual(image["model_output"]["risk_score"], 91.0)
        self.assertEqual(audio["model_output"]["risk_score"], 8.0)
        self.assertFalse(result["calibrated"])

    def test_only_identical_explicit_indicators_are_correlated(self):
        result = fuse_results(
            text={"forensic_result": {"supporting_indicators": ["same domain in screenshot"]}},
            url={"forensic_result": {"supporting_indicators": ["same domain in screenshot"]}},
        )
        self.assertEqual(result["overall_assessment"], "CORRELATED_SUPPORTING_INDICATORS")
        self.assertEqual(result["cross_modal_correlations"][0]["modalities"], ["TEXT", "URL"])
        self.assertIn("not proof", result["cross_modal_correlations"][0]["basis"])

    def test_conflicting_explicit_categories_remain_visible(self):
        result = fuse_results(
            image={"forensic_result": {"findings": [{"effect": "SUPPORTING", "observation": "metadata mismatch"}]}},
            provenance={"forensic_result": {"findings": [{"effect": "CONTRADICTING", "observation": "metadata mismatch"}]}},
        )
        self.assertEqual(result["overall_assessment"], "MIXED_CORRELATED_INDICATORS")
        self.assertEqual(result["cross_modal_correlations"][0]["correlation_type"], "CONFLICTING_LABELS")


if __name__ == "__main__":
    unittest.main()
