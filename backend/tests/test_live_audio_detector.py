from __future__ import annotations

import unittest
from unittest.mock import patch

import numpy as np

from ai_engine.audio.live_detector import classify_pcm_window


class LiveAudioDetectorTests(unittest.TestCase):
    def test_quiet_window_is_inconclusive_and_reports_processing_latency(self):
        pcm = np.zeros(16_000 * 4, dtype="<i2").tobytes()

        result = classify_pcm_window(pcm)

        self.assertEqual(result["signal"], "insufficient_audio")
        self.assertIsNone(result["prediction"])
        self.assertGreaterEqual(result["processing_latency_ms"], 0)
        self.assertFalse(result["calibrated"])

    @patch("ai_engine.audio.live_detector.classify_audio")
    def test_voiced_window_reports_model_signal_without_calibration_claim(self, classify_audio):
        pcm = (np.ones(16_000 * 4, dtype="<i2") * 1500).tobytes()
        classify_audio.return_value = {"prediction": "real", "fake_probability": 0.25}

        result = classify_pcm_window(pcm)

        self.assertEqual(result["signal"], "inconclusive")
        self.assertEqual(result["prediction"], "real")
        self.assertGreaterEqual(result["processing_latency_ms"], 0)
        self.assertFalse(result["calibrated"])
        classify_audio.assert_called_once()

    def test_rejects_invalid_window_duration(self):
        with self.assertRaises(ValueError):
            classify_pcm_window(bytes(16_000 * 2 * 3))


if __name__ == "__main__":
    unittest.main()
