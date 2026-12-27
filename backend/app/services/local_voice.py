"""Offline speech providers used by the authenticated chat voice routes."""

from __future__ import annotations

import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]
MAX_AUDIO_BYTES = 8 * 1024 * 1024
MAX_AUDIO_SECONDS = 60
MAX_SPEECH_CHARS = 4000


@dataclass
class LocalVoiceError(RuntimeError):
    code: str
    message: str
    status_code: int = 503


def _configured_path(setting: str, default: str) -> Path:
    value = os.getenv(setting, default).strip()
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (PROJECT_ROOT / path).resolve()


def _whisper_paths() -> tuple[Path, Path]:
    return (
        _configured_path("DEEPGUARD_WHISPER_CPP_EXE", "models/whisper/whisper-cli.exe"),
        _configured_path("DEEPGUARD_WHISPER_MODEL_PATH", "models/whisper/ggml-base.bin"),
    )


def _windows_tts_ready(powershell: str) -> bool:
    command = (
        "$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Speech; "
        "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; $ready=$false; "
        "try { $ready=($s.GetInstalledVoices().Count -gt 0) } catch { $ready=$false } "
        "finally { if ($s) { $s.Dispose() } }; "
        "if ($ready) { Write-Output 'ready'; exit 0 } else { exit 1 }"
    )
    try:
        result = subprocess.run(
            [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", command],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and result.stdout.strip().casefold() == "ready"


def local_voice_status() -> dict[str, object]:
    executable, model = _whisper_paths()
    found_command = shutil.which(str(executable)) or (str(executable) if executable.is_file() else None)
    has_model = model.is_file()
    powershell = shutil.which("powershell.exe") if sys.platform == "win32" else None
    tts_available = bool(powershell and _windows_tts_ready(powershell))
    transcription_ready = bool(found_command and has_model)
    reasons = []
    if not found_command:
        reasons.append("whisper.cpp executable is missing")
    if not has_model:
        reasons.append("local Whisper model is missing")
    if not tts_available:
        reasons.append("Windows local speech synthesis is unavailable on this host")
    return {
        "provider": "local-only",
        "transcription_engine": "whisper.cpp",
        "transcription_ready": transcription_ready,
        "transcription_executable_found": bool(found_command),
        "transcription_model_found": has_model,
        "transcription_model": str(model.name),
        "tts_engine": "Windows System.Speech (local SAPI)" if sys.platform == "win32" else "unavailable",
        "tts_ready": tts_available,
        "voice_ready": transcription_ready and tts_available,
        "message": "Local speech services are ready." if transcription_ready and tts_available else "; ".join(reasons),
        "audio_retained": False,
        "cloud_fallback": False,
    }


def validate_wav(data: bytes) -> None:
    if not data or len(data) > MAX_AUDIO_BYTES:
        raise LocalVoiceError("invalid_audio", "Audio must be a non-empty WAV file smaller than 8 MB.", 413)
    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            duration = wav.getnframes() / max(wav.getframerate(), 1)
            valid = (
                wav.getnchannels() == 1
                and wav.getsampwidth() == 2
                and wav.getframerate() == 16000
                and wav.getcomptype() == "NONE"
                and 0 < duration <= MAX_AUDIO_SECONDS
            )
    except (wave.Error, EOFError, OSError) as exc:
        raise LocalVoiceError("invalid_audio", "The audio could not be read as a PCM WAV recording.", 400) from exc
    if not valid:
        raise LocalVoiceError("invalid_audio", "Use mono, 16 kHz, 16-bit PCM WAV audio up to 60 seconds.", 400)


def transcribe_local_wav(data: bytes) -> str:
    validate_wav(data)
    executable, model = _whisper_paths()
    binary = shutil.which(str(executable)) or (str(executable) if executable.is_file() else None)
    if not binary:
        raise LocalVoiceError("transcriber_missing", "Install a local whisper.cpp Windows build and set DEEPGUARD_WHISPER_CPP_EXE.")
    if not model.is_file():
        raise LocalVoiceError("speech_model_missing", "The local Whisper model is missing. Place ggml-base.bin in models/whisper or set DEEPGUARD_WHISPER_MODEL_PATH.")

    with tempfile.TemporaryDirectory(prefix="deepguard-voice-") as temporary:
        temporary_path = Path(temporary)
        source = temporary_path / "recording.wav"
        output_prefix = temporary_path / "transcript"
        source.write_bytes(data)
        args = [
            binary,
            "-m", str(model),
            "-f", str(source),
            "-l", "auto",
            "-nt",
            "-np",
            "-t", "4",
            "-otxt",
            "-of", str(output_prefix),
        ]
        try:
            result = subprocess.run(args, capture_output=True, text=True, timeout=120, check=False)
        except subprocess.TimeoutExpired as exc:
            raise LocalVoiceError("transcription_timeout", "Local speech recognition timed out. Try a shorter recording.", 504) from exc
        except OSError as exc:
            raise LocalVoiceError("transcriber_unavailable", "The local speech recognition program could not be started.") from exc
        transcript_file = output_prefix.with_suffix(".txt")
        if result.returncode != 0 or not transcript_file.is_file():
            raise LocalVoiceError("transcription_failed", "Local speech recognition could not transcribe this recording. Try again in a quieter setting.", 422)
        transcript = transcript_file.read_text(encoding="utf-8", errors="replace").strip()
        if not transcript:
            raise LocalVoiceError("empty_transcript", "No speech was recognized. Try speaking clearly and recording again.", 422)
        return transcript[:12000]


def synthesize_local_speech(text: str) -> bytes:
    clean_text = text.strip()
    if not clean_text or len(clean_text) > MAX_SPEECH_CHARS:
        raise LocalVoiceError("invalid_speech_text", "Speech text must contain 1 to 4,000 characters.", 400)
    if sys.platform != "win32":
        raise LocalVoiceError("tts_unavailable", "Local Windows speech synthesis is available only when DeepGuard runs on Windows.")
    powershell = shutil.which("powershell.exe")
    if not powershell:
        raise LocalVoiceError("tts_unavailable", "Windows PowerShell could not be found for local speech synthesis.")
    script = PROJECT_ROOT / "backend" / "app" / "services" / "windows_tts.ps1"
    if not script.is_file():
        raise LocalVoiceError("tts_unavailable", "The local Windows speech adapter is missing.")
    with tempfile.TemporaryDirectory(prefix="deepguard-tts-") as temporary:
        temporary_path = Path(temporary)
        text_path = temporary_path / "speech.txt"
        wav_path = temporary_path / "speech.wav"
        text_path.write_text(clean_text, encoding="utf-8")
        try:
            result = subprocess.run(
                [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script), str(text_path), str(wav_path)],
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise LocalVoiceError("tts_timeout", "Local speech synthesis timed out.", 504) from exc
        except OSError as exc:
            raise LocalVoiceError("tts_unavailable", "Local Windows speech synthesis could not be started.") from exc
        if result.returncode != 0 or not wav_path.is_file():
            raise LocalVoiceError("tts_failed", "Windows did not produce local speech audio. Check that a system voice is installed.", 503)
        return wav_path.read_bytes()
