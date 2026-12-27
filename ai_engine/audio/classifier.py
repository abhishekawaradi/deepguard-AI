from pathlib import Path
import os

import joblib
import librosa
import numpy as np


PROJECT_ROOT = Path(__file__).resolve().parents[2]

MODEL_PATH = Path(os.environ.get(
    "DEEPGUARD_AUDIO_MODEL_PATH",
    PROJECT_ROOT / "ai_engine" / "audio" / "models" / "audio_deepfake_classifier.joblib",
)).expanduser().resolve()


_model = None


def _load_model():
    global _model

    if _model is None:
        if not MODEL_PATH.exists():
            raise FileNotFoundError(
                f"Audio classifier model not found: {MODEL_PATH}"
            )

        _model = joblib.load(MODEL_PATH)

    return _model


def extract_classifier_features(audio_path: str | Path) -> np.ndarray:
    """
    Extract the same 90-dimensional feature vector
    used during classifier training.
    """

    audio_path = Path(audio_path)

    waveform, sample_rate = librosa.load(
        str(audio_path),
        sr=16000,
        mono=True,
    )

    if waveform.size == 0:
        raise ValueError("Audio contains no readable samples.")

    mfcc = librosa.feature.mfcc(
        y=waveform,
        sr=sample_rate,
        n_mfcc=20,
    )

    delta = librosa.feature.delta(mfcc)

    spectral_centroid = librosa.feature.spectral_centroid(
        y=waveform,
        sr=sample_rate,
    )

    spectral_bandwidth = librosa.feature.spectral_bandwidth(
        y=waveform,
        sr=sample_rate,
    )

    spectral_rolloff = librosa.feature.spectral_rolloff(
        y=waveform,
        sr=sample_rate,
    )

    zero_crossing_rate = librosa.feature.zero_crossing_rate(
        waveform
    )

    rms = librosa.feature.rms(y=waveform)

    features = np.concatenate([
        np.mean(mfcc, axis=1),
        np.std(mfcc, axis=1),

        np.mean(delta, axis=1),
        np.std(delta, axis=1),

        [np.mean(spectral_centroid)],
        [np.std(spectral_centroid)],

        [np.mean(spectral_bandwidth)],
        [np.std(spectral_bandwidth)],

        [np.mean(spectral_rolloff)],
        [np.std(spectral_rolloff)],

        [np.mean(zero_crossing_rate)],
        [np.std(zero_crossing_rate)],

        [np.mean(rms)],
        [np.std(rms)],
    ])

    features = features.astype(np.float32)

    if features.shape[0] != 90:
        raise RuntimeError(
            f"Unexpected feature dimension: {features.shape[0]}. "
            "Expected 90."
        )

    return features


def classify_audio(audio_path: str | Path) -> dict:
    """
    Run audio deepfake classification.

    Returns model prediction and class probabilities.
    """

    model = _load_model()

    features = extract_classifier_features(audio_path)
    feature_vector = features.reshape(1, -1)

    prediction = int(model.predict(feature_vector)[0])
    probabilities = model.predict_proba(feature_vector)[0]

    real_probability = float(probabilities[0])
    fake_probability = float(probabilities[1])

    if prediction == 1:
        label = "FAKE"
    else:
        label = "REAL"

    return {
        "status": "COMPLETED",
        "prediction": label,
        "class_id": prediction,
        "real_probability": round(real_probability, 6),
        "fake_probability": round(fake_probability, 6),
        "raw_model_score": round(
            max(real_probability, fake_probability),
            6,
        ),
        "confidence": None,
        "calibrated_probability": None,
        "calibration_status": "CALIBRATION_NOT_AVAILABLE",
        "model": "RandomForestClassifier",
        "feature_type": "MFCC + spectral features",
        "feature_dimension": 90,
        "model_scope": "Prototype ASVspoof 2021 DF subset",
        "calibrated": False,
        "note": (
            "Model probabilities are classifier outputs and are "
            "not calibrated forensic certainty."
        ),
    }
