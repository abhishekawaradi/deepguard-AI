from __future__ import annotations

import io
import os
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from realtime.camera_detector import MAX_FRAME_DIMENSION, classify_live_jpeg_frame


class LiveVideoFrameTests(unittest.TestCase):
    def test_reports_missing_face_cascade_as_a_specific_unavailable_state(self):
        buffer = io.BytesIO()
        Image.new("RGB", (80, 80), color=(128, 128, 128)).save(buffer, format="JPEG")
        detector = Mock()
        detector.empty.return_value = True
        with patch.dict(os.environ, {"DEEPGUARD_FACE_CASCADE_PATH": ""}), patch("realtime.camera_detector.cv2.CascadeClassifier", return_value=detector):
            result = classify_live_jpeg_frame(buffer.getvalue())
        self.assertEqual(result["signal"], "detector_unavailable")
        self.assertEqual(result["model_status"], "FACE_DETECTOR_UNAVAILABLE")
        self.assertIn("cascade XML", result["diagnostic"])

    def test_rejects_non_jpeg_and_oversized_frames(self):
        with self.assertRaises(ValueError):
            classify_live_jpeg_frame(b"not-a-jpeg")
        with self.assertRaises(ValueError):
            classify_live_jpeg_frame(b"\xff\xd8\xff" + b"x" * (512 * 1024))

    def test_rejects_dimensions_above_the_frame_limit_before_model_inference(self):
        buffer = io.BytesIO()
        Image.new("RGB", (MAX_FRAME_DIMENSION + 1, 1), color=(128, 128, 128)).save(buffer, format="JPEG")
        with self.assertRaises(ValueError):
            classify_live_jpeg_frame(buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
