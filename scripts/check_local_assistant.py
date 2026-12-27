"""Verify the configured local chat model and local voice components."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.services.chat_config import get_chat_settings
from backend.app.services.chat_provider import diagnose_provider
from backend.app.services.local_voice import local_voice_status


def main() -> int:
    settings = get_chat_settings()
    diagnostics = asyncio.run(diagnose_provider(settings, test_generation=True))
    voice = local_voice_status()

    report = {
        "chat": {
            "provider": diagnostics["provider"],
            "model": diagnostics["model"],
            "connectivity": diagnostics["connectivity"],
            "model_available": diagnostics["model_available"],
            "test_generation": diagnostics["test_generation"],
            "error_code": diagnostics["error_code"],
            "message": diagnostics["message"],
        },
        "voice": {
            "transcription_engine": voice["transcription_engine"],
            "transcription_ready": voice["transcription_ready"],
            "tts_engine": voice["tts_engine"],
            "tts_ready": voice["tts_ready"],
            "voice_ready": voice["voice_ready"],
            "cloud_fallback": voice["cloud_fallback"],
            "audio_retained": voice["audio_retained"],
            "message": voice["message"],
        },
    }
    print(json.dumps(report, indent=2))
    return 0 if diagnostics["test_generation"] == "succeeded" and voice["voice_ready"] else 1


if __name__ == "__main__":
    sys.exit(main())
