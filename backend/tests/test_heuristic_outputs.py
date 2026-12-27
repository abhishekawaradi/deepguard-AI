import unittest

from ai_engine.text.risk_engine import assess_text_risk
from ai_engine.url.detector import analyze_url


class HeuristicOutputTests(unittest.TestCase):
    def test_url_score_does_not_fabricate_confidence(self):
        result = analyze_url("https://example.com/account")
        classification = result["ai_classification"]
        self.assertIsNone(classification["confidence"])
        self.assertEqual(classification["confidence_status"], "NOT_VALIDATED")
        self.assertIn("does not establish fraud", classification["note"])

    def test_malformed_url_is_rejected(self):
        with self.assertRaises(ValueError):
            analyze_url("not a URL")

    def test_text_heuristic_reports_indicators_not_a_fraud_finding(self):
        entities = {
            "otp_indicators": ["OTP"],
            "credential_indicators": ["password"],
            "payment_indicators": ["payment"],
            "urls": [],
        }
        result = assess_text_risk(entities, "Send password and OTP")
        self.assertEqual(result["prediction"], "HIGH_RISK_TEXT_INDICATORS_DETECTED")
        self.assertIn("not conclusive proof", result["note"])


if __name__ == "__main__":
    unittest.main()
