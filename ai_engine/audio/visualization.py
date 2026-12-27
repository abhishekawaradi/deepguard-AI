from pathlib import Path

import librosa
import librosa.display
import matplotlib.pyplot as plt
import numpy as np


def generate_audio_visualizations(audio_path, output_dir):
    audio_path = Path(audio_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    waveform, sample_rate = librosa.load(
        str(audio_path),
        sr=None,
        mono=True,
    )

    if waveform.size == 0:
        raise RuntimeError("Audio contains no readable samples.")

    # ---------------------------------------------------------
    # 1. Waveform
    # ---------------------------------------------------------
    waveform_path = output_dir / "waveform.png"

    plt.figure(figsize=(12, 4))
    librosa.display.waveshow(
        waveform,
        sr=sample_rate,
    )
    plt.title("Audio Waveform")
    plt.xlabel("Time (seconds)")
    plt.ylabel("Amplitude")
    plt.tight_layout()
    plt.savefig(waveform_path, dpi=150)
    plt.close()

    # ---------------------------------------------------------
    # 2. Spectrogram
    # ---------------------------------------------------------
    spectrogram_path = output_dir / "spectrogram.png"

    spectrogram = librosa.feature.melspectrogram(
        y=waveform,
        sr=sample_rate,
        n_mels=128,
        fmax=min(8000, sample_rate // 2),
    )

    spectrogram_db = librosa.power_to_db(
        spectrogram,
        ref=np.max,
    )

    plt.figure(figsize=(12, 5))
    librosa.display.specshow(
        spectrogram_db,
        sr=sample_rate,
        x_axis="time",
        y_axis="mel",
    )
    plt.colorbar(format="%+2.0f dB")
    plt.title("Mel Spectrogram")
    plt.tight_layout()
    plt.savefig(spectrogram_path, dpi=150)
    plt.close()

    # ---------------------------------------------------------
    # 3. MFCC
    # ---------------------------------------------------------
    mfcc_path = output_dir / "mfcc.png"

    mfcc = librosa.feature.mfcc(
        y=waveform,
        sr=sample_rate,
        n_mfcc=13,
    )

    plt.figure(figsize=(12, 5))
    librosa.display.specshow(
        mfcc,
        sr=sample_rate,
        x_axis="time",
    )
    plt.colorbar()
    plt.title("MFCC Feature Map")
    plt.ylabel("MFCC Coefficient")
    plt.tight_layout()
    plt.savefig(mfcc_path, dpi=150)
    plt.close()

    return {
        "status": "READY",
        "waveform": str(waveform_path),
        "spectrogram": str(spectrogram_path),
        "mfcc": str(mfcc_path),
    }