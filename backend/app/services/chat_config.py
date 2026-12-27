"""Bounded configuration for optional external assistant generation."""

from __future__ import annotations

import os
from dataclasses import dataclass
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / ".env", override=False)


def _bounded_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(maximum, value))


def _bounded_float(name: str, default: float, minimum: float, maximum: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    if not value == value:  # Reject NaN without importing math for configuration only.
        value = default
    return max(minimum, min(maximum, value))


@dataclass(frozen=True)
class ChatSettings:
    provider: str
    model: str
    api_key: str
    base_url: str | None
    timeout_seconds: float
    max_output_tokens: int
    context_messages: int
    max_message_chars: int
    requests_per_minute: int

    @property
    def configured(self) -> bool:
        return self.config_error is None

    @property
    def config_error(self) -> str | None:
        if self.provider not in {"openai", "openai-compatible", "ollama"}:
            return "unsupported_provider"
        if not self.model:
            return "missing_model"
        if self.provider == "openai":
            return None if self.api_key else "missing_credentials"
        if not self.base_url:
            return "missing_endpoint"
        if self.provider == "ollama":
            return None if _is_loopback_url(self.base_url) else "invalid_local_endpoint"
        return None if self.api_key else "missing_credentials"

    @property
    def external_provider(self) -> bool:
        if self.provider == "openai":
            return True
        if self.provider != "openai-compatible" or not self.base_url:
            return False
        return not _is_loopback_url(self.base_url)


def _is_loopback_url(value: str) -> bool:
    try:
        hostname = (urlparse(value).hostname or "").casefold()
        if hostname == "localhost":
            return True
        return ip_address(hostname).is_loopback
    except ValueError:
        return False


def get_chat_settings() -> ChatSettings:
    # Local inference is the zero-cost, privacy-preserving default. Hosted providers
    # remain an explicit administrator opt-in and still require per-message consent.
    provider = os.getenv("DEEPGUARD_AI_PROVIDER", "ollama").strip().lower()
    api_key = os.getenv("DEEPGUARD_AI_API_KEY", "").strip()
    if not api_key and provider == "openai":
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
    base_url = os.getenv("DEEPGUARD_AI_BASE_URL", "").strip() or None
    if provider == "ollama" and not base_url:
        base_url = "http://127.0.0.1:11434"
    if provider == "ollama" and not api_key:
        # Ollama's local OpenAI-compatible endpoint accepts any non-empty key.
        api_key = "ollama-local"
    return ChatSettings(
        provider=provider,
        model=os.getenv("DEEPGUARD_AI_MODEL", "llama3.2:3b").strip() or "llama3.2:3b",
        api_key=api_key,
        base_url=base_url,
        timeout_seconds=_bounded_float("DEEPGUARD_AI_TIMEOUT_SECONDS", 60.0, 5.0, 180.0),
        max_output_tokens=_bounded_int("DEEPGUARD_AI_MAX_OUTPUT_TOKENS", 1200, 128, 4000),
        context_messages=_bounded_int("DEEPGUARD_CHAT_CONTEXT_MESSAGES", 20, 4, 40),
        max_message_chars=_bounded_int("DEEPGUARD_CHAT_MAX_MESSAGE_CHARS", 8000, 512, 20000),
        requests_per_minute=_bounded_int("DEEPGUARD_CHAT_REQUESTS_PER_MINUTE", 12, 1, 60),
    )
