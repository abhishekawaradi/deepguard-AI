"""Short-window face-frame screening for explicitly shared browser calls."""

from __future__ import annotations

import tempfile
import os
from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from ai_engine.models.deepfake_classifier import run_deepfake_classification


MAX_FRAME_BYTES = 512 * 1024
MAX_FRAME_PIXELS = 16_000_000
MAX_FRAME_DIMENSION = 4096


def classify_live_jpeg_frame(frame: bytes) -> dict[str, object]:
    """Crop the largest detected face from one JPEG and screen it in memory.

    The existing image model is a research prototype. This helper returns its
    class lean, raw score, and compatible calibrated score when available; it
    never presents model output as forensic certainty. Temporary face crops
    are deleted when the call returns.
    """
    if not isinstance(frame, bytes) or not frame or len(frame) > MAX_FRAME_BYTES:
        raise ValueError("Live video frames must be non-empty JPEGs no larger than 512 KB.")
    if not frame.startswith(b"\xff\xd8\xff"):
        raise ValueError("Live video frames must use JPEG encoding.")

    with Image.open(BytesIO(frame)) as opened:
        if opened.format != "JPEG":
            raise ValueError("Live video frames must use JPEG encoding.")
        declared_width, declared_height = opened.size
        if (
            declared_width <= 0
            or declared_height <= 0
            or declared_width > MAX_FRAME_DIMENSION
            or declared_height > MAX_FRAME_DIMENSION
            or declared_width * declared_height > MAX_FRAME_PIXELS
        ):
            raise ValueError("Live video frame dimensions exceed the supported limit.")
        opened.verify()

    image = cv2.imdecode(np.frombuffer(frame, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Live video frame could not be decoded.")
    height, width = image.shape[:2]
    if width <= 0 or height <= 0 or width > MAX_FRAME_DIMENSION or height > MAX_FRAME_DIMENSION or width * height > MAX_FRAME_PIXELS:
        raise ValueError("Live video frame dimensions exceed the supported limit.")

    configured_cascade = os.getenv("DEEPGUARD_FACE_CASCADE_PATH", "").strip()
    project_cascade = Path(__file__).resolve().parents[1] / "ai_engine" / "models" / "liveshield" / "haarcascade_frontalface_default.xml"
    cascade_path = (
        Path(configured_cascade).expanduser()
        if configured_cascade
        else project_cascade if project_cascade.is_file()
        else Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    )
    detector = cv2.CascadeClassifier(str(cascade_path))
    if detector.empty():
        return {
            "signal": "detector_unavailable",
            "fake_probability": None,
            "face_count": 0,
            "calibrated": False,
            "model_status": "FACE_DETECTOR_UNAVAILABLE",
            "diagnostic": "OpenCV Haar face-cascade XML is missing or unreadable. Configure DEEPGUARD_FACE_CASCADE_PATH to a valid cascade file.",
        }

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    faces = detector.detectMultiScale(
        gray,
        scaleFactor=1.1,
        minNeighbors=5,
        minSize=(48, 48),
    )
    if len(faces) == 0:
        return {
            "signal": "insufficient_visual_evidence",
            "fake_probability": None,
            "face_count": 0,
            "calibrated": False,
        }

    x, y, face_width, face_height = max(faces, key=lambda box: int(box[2]) * int(box[3]))
    padding_x = int(face_width * 0.2)
    padding_y = int(face_height * 0.2)
    left = max(0, int(x) - padding_x)
    top = max(0, int(y) - padding_y)
    right = min(width, int(x + face_width + padding_x))
    bottom = min(height, int(y + face_height + padding_y))
    face_crop = image[top:bottom, left:right]
    if face_crop.size == 0:
        return {
            "signal": "insufficient_visual_evidence",
            "fake_probability": None,
            "face_count": int(len(faces)),
            "calibrated": False,
        }

    with tempfile.TemporaryDirectory(prefix="deepguard-live-frame-") as directory:
        crop_path = Path(directory) / "face.jpg"
        if not cv2.imwrite(str(crop_path), face_crop, [cv2.IMWRITE_JPEG_QUALITY, 92]):
            raise RuntimeError("The temporary face crop could not be prepared.")
        classification = run_deepfake_classification(crop_path)

    probability = classification.get("fake_probability")
    if probability is None:
        return {
            "signal": "detector_unavailable",
            "fake_probability": None,
            "face_count": int(len(faces)),
            "model_status": classification.get("model_status", classification.get("status", "NOT_REPORTED")),
            "diagnostic": "The image classifier did not return a usable score for this frame.",
            "calibrated": False,
        }
    probability = float(probability)
    calibrated_probability = classification.get("calibrated_fake_probability")
    try:
        calibrated_probability = float(calibrated_probability)
    except (TypeError, ValueError):
        calibrated_probability = None
    calibrated = bool(classification.get("calibrated")) and calibrated_probability is not None and 0 <= calibrated_probability <= 1
    decision_probability = calibrated_probability if calibrated else probability
    if decision_probability >= 0.80:
        signal = "possible_visual_synthetic"
    elif decision_probability <= 0.20:
        signal = "no_strong_visual_synthetic_signal"
    else:
        signal = "inconclusive"
    prediction = classification.get("prediction")
    if calibrated:
        prediction = "fake" if calibrated_probability >= 0.5 else "real"
    return {
        "signal": signal,
        "prediction": prediction,
        "fake_probability": round(probability, 4),
        "calibrated_fake_probability": round(calibrated_probability, 4) if calibrated else None,
        "calibration_status": classification.get("calibration_status", "NOT_CONFIGURED"),
        "calibration_scope": "image_frame",
        "face_count": int(len(faces)),
        "calibrated": calibrated,
        "model": classification.get("model", "ResNet18 prototype"),
        "model_version": classification.get("model_version", "NOT_REPORTED"),
        "model_status": classification.get("model_status", classification.get("status", "NOT_REPORTED")),
        "model_identifier": classification.get("model_identifier"),
        "checkpoint_sha256": classification.get("checkpoint_sha256"),
        "frame_width": width,
        "frame_height": height,
    }
