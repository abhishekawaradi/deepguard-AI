from pathlib import Path

import librosa
import numpy as np


def extract_audio_features(audio_path: str | Path):
    audio_path = Path(audio_path)

    if not audio_path.exists():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    waveform, sample_rate = librosa.load(
        str(audio_path),
        sr=None,
        mono=True,
    )

    if waveform.size == 0:
        raise RuntimeError("Audio contains no readable samples.")

    duration = float(len(waveform) / sample_rate)

    rms = librosa.feature.rms(y=waveform)[0]

    zero_crossing_rate = librosa.feature.zero_crossing_rate(
        waveform
    )[0]

    spectral_centroid = librosa.feature.spectral_centroid(
        y=waveform,
        sr=sample_rate,
    )[0]

    spectral_bandwidth = librosa.feature.spectral_bandwidth(
        y=waveform,
        sr=sample_rate,
    )[0]

    spectral_rolloff = librosa.feature.spectral_rolloff(
        y=waveform,
        sr=sample_rate,
    )[0]

    mfcc = librosa.feature.mfcc(
        y=waveform,
        sr=sample_rate,
        n_mfcc=13,
    )

    return {
        "status": "AVAILABLE",
        "sample_rate": int(sample_rate),
        "sample_count": int(len(waveform)),
        "duration_seconds": round(duration, 3),
        "channels": 1,
        "rms_mean": round(float(np.mean(rms)), 6),
        "rms_std": round(float(np.std(rms)), 6),
        "zero_crossing_rate_mean": round(
            float(np.mean(zero_crossing_rate)), 6
        ),
        "spectral_centroid_mean": round(
            float(np.mean(spectral_centroid)), 3
        ),
        "spectral_bandwidth_mean": round(
            float(np.mean(spectral_bandwidth)), 3
        ),
        "spectral_rolloff_mean": round(
            float(np.mean(spectral_rolloff)), 3
        ),
        "mfcc_mean": [
            round(float(value), 6)
            for value in np.mean(mfcc, axis=1)
        ],
        "mfcc_std": [
            round(float(value), 6)
            for value in np.std(mfcc, axis=1)
        ],
    }