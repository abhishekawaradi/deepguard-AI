"""Local malicious URL signature checks (no outbound network calls)."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse


SHORTENER_DOMAINS = {
    "bit.ly", "tinyurl.com", "t.co", "goo.gl", "ow.ly", "is.gd",
    "buff.ly", "cutt.ly", "shorturl.at", "rebrand.ly", "tiny.cc",
}

EXECUTABLE_OR_ARCHIVE_EXTENSIONS = (".apk", ".exe", ".msi", ".bat", ".ps1", ".scr", ".vbs", ".zip", ".rar")


def inspect_url_signatures(url: str) -> dict[str, Any]:
    """Check URL structure for credential lures, shorteners, open-redirect params, and payload extensions."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path_lower = (parsed.path or "").lower()
    query_lower = (parsed.query or "").lower()
    signals: list[dict[str, Any]] = []
    points = 0.0

    if "@" in parsed.netloc:
        points += 30.0
        signals.append({
            "indicator": "userinfo_obfuscation",
            "severity": "HIGH",
            "description": "URL contains '@' userinfo segment, a classic trick to spoof the visible domain.",
            "mitre_attack": "T1566.002",
        })

    if host in SHORTENER_DOMAINS:
        points += 18.0
        signals.append({
            "indicator": "url_shortener",
            "severity": "MEDIUM",
            "description": f"URL uses link shortener '{host}', masking the final destination.",
        })

    if any(path_lower.endswith(ext) for ext in EXECUTABLE_OR_ARCHIVE_EXTENSIONS):
        points += 25.0
        signals.append({
            "indicator": "direct_payload_download_path",
            "severity": "HIGH",
            "description": "URL path points directly to an executable, script, APK, or archive download.",
            "mitre_attack": "T1204.002",
        })

    if any(token in query_lower for token in ("redirect=", "next=http", "url=http", "continue=http", "token=")):
        points += 15.0
        signals.append({
            "indicator": "redirect_or_token_parameter",
            "severity": "MEDIUM",
            "description": "Query string contains redirect or token parameters often abused in phishing chains.",
        })

    return {
        "url": url,
        "scheme": parsed.scheme.lower(),
        "hostname": host,
        "signals": signals,
        "risk_points": min(80.0, points),
    }
