"""Offline-first C2PA Content Credentials inspection through c2patool."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any


DEFAULT_TIMEOUT_SECONDS = 12
MAX_REPORT_BYTES = 2 * 1024 * 1024
SUPPORTED_EXTENSIONS = {
    ".avif", ".bmp", ".gif", ".heic", ".heif", ".jpeg", ".jpg", ".m4a",
    ".m4v", ".mkv", ".mov", ".mp3", ".mp4", ".png", ".tif", ".tiff",
    ".wav", ".webm", ".webp",
}


def _find_validator() -> str | None:
    configured = os.getenv("DEEPGUARD_C2PATOOL_PATH", "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return str(candidate.resolve())
        return shutil.which(configured)
    return shutil.which("c2patool")


def _validation_codes(value: Any) -> list[str]:
    codes: list[str] = []

    def visit(node: Any, under_validation: bool = False) -> None:
        if isinstance(node, dict):
            for key, child in node.items():
                if key == "code" and under_validation and isinstance(child, str):
                    code = child.strip()[:160]
                    if code and code not in codes:
                        codes.append(code)
                else:
                    visit(child, under_validation or key == "validation_status")
        elif isinstance(node, list):
            for child in node:
                visit(child, under_validation)

    visit(value)
    return codes[:50]


def _manifest_count(report: dict[str, Any]) -> int:
    manifests = report.get("manifests")
    if isinstance(manifests, dict):
        return len(manifests)
    if isinstance(manifests, list):
        return len(manifests)
    return int(bool(report.get("active_manifest")))


def verify_content_credentials(file_path: str | Path) -> dict[str, Any]:
    """Return bounded C2PA inspection metadata without fetching remote content.

    c2patool is optional. It receives the analysis working copy as a positional
    argument and runs with a temporary settings file that disables remote
    manifest and OCSP network fetches. The input file is never modified.
    """
    path = Path(file_path)
    base = {
        "validator": "c2patool",
        "network_fetch_enabled": False,
        "trust_status": "NOT_ASSESSED",
        "manifest_count": 0,
        "validation_codes": [],
    }
    if not path.is_file():
        return {**base, "status": "INPUT_UNAVAILABLE"}
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        return {**base, "status": "UNSUPPORTED_FILE_TYPE"}

    executable = _find_validator()
    if not executable:
        return {**base, "status": "VALIDATOR_NOT_AVAILABLE"}

    settings_text = (
        "[verify]\n"
        "verify_after_reading = true\n"
        "verify_trust = true\n"
        "remote_manifest_fetch = false\n"
        "ocsp_fetch = false\n"
    )
    try:
        with tempfile.TemporaryDirectory(prefix="deepguard-c2pa-") as temp_name:
            temp_dir = Path(temp_name)
            settings_path = temp_dir / "offline-settings.toml"
            settings_path.write_text(settings_text, encoding="utf-8")
            stdout_path = temp_dir / "validator-output.json"
            stderr_path = temp_dir / "validator-stderr.txt"
            env = os.environ.copy()
            env["C2PATOOL_SETTINGS"] = str(settings_path)
            for variable in (
                "C2PATOOL_TRUST_ANCHORS",
                "C2PATOOL_ALLOWED_LIST",
                "C2PATOOL_TRUST_CONFIG",
                "C2PATOOL_TRUST_LIST_URI",
            ):
                env.pop(variable, None)
            with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
                try:
                    completed = subprocess.run(
                        [executable, str(path), "--settings", str(settings_path)],
                        stdin=subprocess.DEVNULL,
                        stdout=stdout,
                        stderr=stderr,
                        timeout=DEFAULT_TIMEOUT_SECONDS,
                        check=False,
                        env=env,
                        cwd=temp_dir,
                    )
                except subprocess.TimeoutExpired:
                    return {**base, "status": "VALIDATOR_TIMEOUT"}

            if stdout_path.stat().st_size > MAX_REPORT_BYTES:
                return {**base, "status": "VALIDATOR_OUTPUT_LIMIT_EXCEEDED"}
            output_text = stdout_path.read_text(encoding="utf-8", errors="replace").strip()
            stderr_text = stderr_path.read_text(encoding="utf-8", errors="replace")[:4096]
            if not output_text and re.search(r"\bno claim found\b|\bno c2pa manifests\b|\bno manifests\b", stderr_text, re.IGNORECASE):
                return {**base, "status": "NO_CONTENT_CREDENTIALS_FOUND", "validator_exit_code": completed.returncode}
            try:
                report = json.loads(output_text) if output_text else {}
            except json.JSONDecodeError:
                if re.search(r"\bno claim found\b|\bno c2pa manifests\b|\bno manifests\b", f"{output_text}\n{stderr_text}", re.IGNORECASE):
                    return {**base, "status": "NO_CONTENT_CREDENTIALS_FOUND", "validator_exit_code": completed.returncode}
                return {**base, "status": "VALIDATOR_OUTPUT_INVALID", "validator_exit_code": completed.returncode}
    except OSError:
        return {**base, "status": "VALIDATOR_EXECUTION_FAILED"}

    if not isinstance(report, dict):
        return {**base, "status": "VALIDATOR_OUTPUT_INVALID", "validator_exit_code": completed.returncode}

    count = _manifest_count(report)
    codes = _validation_codes(report)
    if count == 0:
        status = "NO_CONTENT_CREDENTIALS_FOUND" if completed.returncode == 0 else "VALIDATOR_REPORTED_ERROR"
    elif completed.returncode != 0:
        status = "MANIFEST_PRESENT_VALIDATION_INCOMPLETE"
    elif codes:
        status = "MANIFEST_PRESENT_WITH_VALIDATION_FINDINGS"
    else:
        status = "MANIFEST_PRESENT_VALIDATION_REPORTED"
    return {
        **base,
        "status": status,
        "manifest_count": count,
        "active_manifest_present": bool(report.get("active_manifest")),
        "validation_codes": codes,
        "validation_codes_truncated": len(codes) == 50,
        "validator_exit_code": completed.returncode,
        "trust_status": "NOT_ASSESSED",
        "validation_scope": "Local cryptographic/content validation; certificate trust depends on the validator's available trust data.",
    }
