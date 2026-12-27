"""Short-window speech spoof screening for explicitly shared live-call audio."""

from __future__ import annotations

import tempfile
import time
import wave
from pathlib import Path

import numpy as np

from ai_engine.audio.classifier import classify_audio


SAMPLE_RATE = 16_000
CHANNELS = 1
SAMPLE_WIDTH = 2
MIN_WINDOW_SECONDS = 4


def classify_pcm_window(pcm: bytes) -> dict[str, object]:
    """Classify one mono 16 kHz PCM16 window, deleting its temporary WAV."""
    started_at = time.perf_counter()
    if not pcm or len(pcm) % SAMPLE_WIDTH:
        raise ValueError("Live audio must be 16-bit mono PCM.")
    duration = len(pcm) / (SAMPLE_RATE * SAMPLE_WIDTH)
    if duration < MIN_WINDOW_SECONDS or duration > 5:
        raise ValueError("Live audio windows must be between four and five seconds.")

    samples = np.frombuffer(pcm, dtype="<i2")
    rms = float(np.sqrt(np.mean(np.square(samples.astype(np.float32)))))
    if rms < 90:
        return {
            "signal": "insufficient_audio",
            "prediction": None,
            "fake_probability": None,
            "duration_seconds": round(duration, 2),
            "calibrated": False,
            "processing_latency_ms": round((time.perf_counter() - started_at) * 1000, 1),
        }

    with tempfile.TemporaryDirectory(prefix="deepguard-live-audio-") as directory:
        wav_path = Path(directory) / "window.wav"
        with wave.open(str(wav_path), "wb") as wav:
            wav.setnchannels(CHANNELS)
            wav.setsampwidth(SAMPLE_WIDTH)
            wav.setframerate(SAMPLE_RATE)
            wav.writeframes(pcm)
        result = classify_audio(wav_path)

    fake_probability = float(result["fake_probability"])
    if fake_probability >= 0.80:
        signal = "possible_synthetic"
    elif fake_probability <= 0.20:
        signal = "no_strong_synthetic_signal"
    else:
        signal = "inconclusive"
    return {
        "signal": signal,
        "prediction": result.get("prediction"),
        "fake_probability": round(fake_probability, 4),
        "calibrated_fake_probability": result.get("calibrated_probability"),
        "calibration_status": result.get("calibration_status", "CALIBRATION_NOT_AVAILABLE"),
        "duration_seconds": round(duration, 2),
        "calibrated": bool(result.get("calibrated", False)),
        "model": result.get("model", "RandomForestClassifier"),
        "model_version": "NOT_REPORTED",
        "processing_latency_ms": round((time.perf_counter() - started_at) * 1000, 1),
    }
