from __future__ import annotations

import io
import os
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from backend.app.services.local_voice import (
    LocalVoiceError,
    local_voice_status,
    synthesize_local_speech,
    transcribe_local_wav,
    validate_wav,
)


def pcm_wav(seconds: float = 0.5) -> bytes:
    frames = int(16000 * seconds)
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * frames)
    return output.getvalue()


class LocalVoiceTests(unittest.TestCase):
    def test_local_status_never_claims_cloud_fallback_or_audio_retention(self):
        result = local_voice_status()
        self.assertEqual(result["provider"], "local-only")
        self.assertFalse(result["cloud_fallback"])
        self.assertFalse(result["audio_retained"])

    def test_local_voice_status_reports_available_local_components(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executable = root / "whisper-cli.exe"
            model = root / "ggml-base.bin"
            executable.write_bytes(b"mock executable placeholder")
            model.write_bytes(b"mock local model placeholder")
            with patch.dict(os.environ, {
                "DEEPGUARD_WHISPER_CPP_EXE": str(executable),
                "DEEPGUARD_WHISPER_MODEL_PATH": str(model),
            }, clear=False), patch("backend.app.services.local_voice.sys.platform", "win32"), patch(
                "backend.app.services.local_voice.shutil.which",
                side_effect=lambda command: "powershell.exe" if command == "powershell.exe" else None,
            ), patch("backend.app.services.local_voice._windows_tts_ready", return_value=True):
                result = local_voice_status()

        self.assertTrue(result["transcription_ready"])
        self.assertTrue(result["transcription_executable_found"])
        self.assertTrue(result["transcription_model_found"])
        self.assertTrue(result["tts_ready"])
        self.assertTrue(result["voice_ready"])
        self.assertFalse(result["cloud_fallback"])
        self.assertFalse(result["audio_retained"])

    def test_local_voice_status_reports_missing_assets_and_disabled_tts_honestly(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {
            "DEEPGUARD_WHISPER_CPP_EXE": str(Path(temporary) / "missing.exe"),
            "DEEPGUARD_WHISPER_MODEL_PATH": str(Path(temporary) / "missing.bin"),
        }, clear=False), patch("backend.app.services.local_voice.sys.platform", "linux"), patch(
            "backend.app.services.local_voice.shutil.which", return_value=None
        ):
            result = local_voice_status()

        self.assertFalse(result["transcription_ready"])
        self.assertFalse(result["transcription_executable_found"])
        self.assertFalse(result["transcription_model_found"])
        self.assertFalse(result["tts_ready"])
        self.assertFalse(result["voice_ready"])
        self.assertIn("whisper.cpp executable is missing", result["message"])
        self.assertIn("local Whisper model is missing", result["message"])
        self.assertIn("speech synthesis is unavailable", result["message"])
        self.assertFalse(result["cloud_fallback"])
        self.assertFalse(result["audio_retained"])

    def test_local_voice_status_keeps_transcription_available_when_tts_is_unavailable(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executable = root / "whisper-cli"
            model = root / "ggml-base.bin"
            executable.write_bytes(b"mock executable placeholder")
            model.write_bytes(b"mock local model placeholder")
            with patch.dict(os.environ, {
                "DEEPGUARD_WHISPER_CPP_EXE": str(executable),
                "DEEPGUARD_WHISPER_MODEL_PATH": str(model),
            }, clear=False), patch("backend.app.services.local_voice.sys.platform", "linux"), patch(
                "backend.app.services.local_voice.shutil.which", return_value=None
            ):
                result = local_voice_status()

        self.assertTrue(result["transcription_ready"])
        self.assertFalse(result["tts_ready"])
        self.assertFalse(result["voice_ready"])
        self.assertIn("speech synthesis is unavailable", result["message"])

    def test_local_speech_synthesis_uses_the_bundled_windows_adapter(self):
        def run(args, **kwargs):
            Path(args[-1]).write_bytes(b"RIFF-local-test-audio")
            return subprocess.CompletedProcess(args, 0, "", "")

        with patch("backend.app.services.local_voice.sys.platform", "win32"), patch(
            "backend.app.services.local_voice.shutil.which", return_value="powershell.exe"
        ), patch("backend.app.services.local_voice.subprocess.run", side_effect=run) as mocked_run:
            audio = synthesize_local_speech("Local voice reply")

        self.assertEqual(audio, b"RIFF-local-test-audio")
        args = mocked_run.call_args.args[0]
        self.assertIn("-ExecutionPolicy", args)
        self.assertIn("Bypass", args)
        self.assertIn("windows_tts.ps1", args[-3])
        self.assertEqual(mocked_run.call_args.kwargs["timeout"], 45)

    def test_wav_validation_accepts_mono_16khz_pcm_and_rejects_other_audio(self):
        validate_wav(pcm_wav())
        with self.assertRaises(LocalVoiceError) as error:
            validate_wav(b"not a wave file")
        self.assertEqual(error.exception.code, "invalid_audio")

    def test_transcription_uses_configured_local_cli_and_model_with_mocked_process(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            binary = root / "whisper-cli.exe"
            model = root / "ggml-base.bin"
            binary.write_bytes(b"mock executable placeholder")
            model.write_bytes(b"mock local model placeholder")
            env = {
                "DEEPGUARD_WHISPER_CPP_EXE": str(binary),
                "DEEPGUARD_WHISPER_MODEL_PATH": str(model),
            }

            def run(args, **kwargs):
                output_prefix = Path(args[args.index("-of") + 1])
                output_prefix.with_suffix(".txt").write_text("recognized local words", encoding="utf-8")
                return subprocess.CompletedProcess(args, 0, "", "")

            with patch.dict(os.environ, env, clear=False), patch(
                "backend.app.services.local_voice.subprocess.run", side_effect=run
            ) as mocked_run:
                transcript = transcribe_local_wav(pcm_wav())
            self.assertEqual(transcript, "recognized local words")
            self.assertEqual(mocked_run.call_args.kwargs["timeout"], 120)
            self.assertIn("-otxt", mocked_run.call_args.args[0])

    def test_missing_local_model_returns_actionable_error_without_download(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch.dict(os.environ, {
                "DEEPGUARD_WHISPER_CPP_EXE": str(Path(temporary) / "missing.exe"),
                "DEEPGUARD_WHISPER_MODEL_PATH": str(Path(temporary) / "missing.bin"),
            }, clear=False):
                with self.assertRaises(LocalVoiceError) as error:
                    transcribe_local_wav(pcm_wav())
            self.assertEqual(error.exception.code, "transcriber_missing")


if __name__ == "__main__":
    unittest.main()
