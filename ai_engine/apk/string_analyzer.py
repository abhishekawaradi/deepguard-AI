from __future__ import annotations

import base64
import binascii
import re
import zipfile
from pathlib import Path
from typing import Any


URL_RE = re.compile(
    rb"https?://[^\x00-\x20\"'<>]{4,500}",
    re.IGNORECASE,
)

IP_RE = re.compile(
    rb"\b(?:\d{1,3}\.){3}\d{1,3}\b"
)

DOMAIN_RE = re.compile(
    rb"\b[a-zA-Z0-9][a-zA-Z0-9.-]{2,100}\.[a-zA-Z]{2,24}\b"
)

BASE64_RE = re.compile(
    rb"\b[A-Za-z0-9+/]{24,}={0,2}\b"
)

SUSPICIOUS_KEYWORDS = {
    b"password": "credential-related string",
    b"passwd": "credential-related string",
    b"credential": "credential-related string",
    b"token": "authentication-token-related string",
    b"apikey": "API-key-related string",
    b"api_key": "API-key-related string",
    b"secret": "secret-related string",
    b"webhook": "webhook-related string",
    b"phishing": "phishing-related string",
    b"keylogger": "keylogging-related string",
    b"root": "root-related string",
    b"su -c": "privileged shell-related string",
    b"shell": "shell-related string",
    b"cmd.exe": "command-execution-related string",
    b"powershell": "PowerShell-related string",
    b"eval(": "dynamic evaluation-related string",
    b"runtime.exec": "runtime command-execution-related string",
    b"loadlibrary": "native-library loading-related string",
    b"frida": "Frida-related string",
    b"magisk": "Magisk-related string",
    b"busybox": "BusyBox-related string",
}

SUSPICIOUS_DOMAIN_TERMS = {
    "bit.ly",
    "tinyurl.com",
    "t.co",
    "goo.gl",
    "is.gd",
    "cutt.ly",
    "rb.gy",
    "shorturl.at",
}

SUSPICIOUS_TLDS = {
    ".zip",
    ".mov",
    ".click",
    ".top",
    ".xyz",
    ".buzz",
    ".gq",
    ".tk",
    ".ml",
    ".cf",
    ".ga",
}


def _decode_base64_candidate(value: bytes) -> str | None:
    try:
        decoded = base64.b64decode(
            value,
            validate=True,
        )

        if not decoded:
            return None

        text = decoded.decode(
            "utf-8",
            errors="ignore",
        ).strip()

        if len(text) < 6:
            return None

        printable = sum(
            1 for char in text
            if char.isprintable()
        )

        if printable / len(text) < 0.85:
            return None

        return text[:500]

    except (
        ValueError,
        binascii.Error,
        UnicodeDecodeError,
    ):
        return None


def analyze_strings(
    apk_path: str | Path,
    structure: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Extract and statically inspect strings from APK contents.

    No APK code is executed.
    """

    path = Path(apk_path)

    urls: set[str] = set()
    ip_addresses: set[str] = set()
    domains: set[str] = set()
    suspicious_strings: list[dict[str, Any]] = []
    decoded_strings: list[str] = []
    analyzed_files = 0

    with zipfile.ZipFile(path, "r") as archive:
        for info in archive.infolist():

            if info.is_dir():
                continue

            # Avoid scanning enormous individual resources.
            if info.file_size > 20 * 1024 * 1024:
                continue

            try:
                with archive.open(info) as member:
                    data = member.read(20 * 1024 * 1024)
            except Exception:
                continue

            analyzed_files += 1

            for match in URL_RE.findall(data):
                try:
                    value = match.decode(
                        "utf-8",
                        errors="ignore",
                    ).strip()

                    if value:
                        urls.add(value)
                except Exception:
                    continue

            for match in IP_RE.findall(data):
                try:
                    value = match.decode(
                        "ascii",
                        errors="ignore",
                    )

                    octets = value.split(".")

                    if len(octets) == 4 and all(
                        0 <= int(octet) <= 255
                        for octet in octets
                    ):
                        ip_addresses.add(value)

                except Exception:
                    continue

            for match in DOMAIN_RE.findall(data):
                try:
                    value = match.decode(
                        "ascii",
                        errors="ignore",
                    ).lower()

                    if "." in value:
                        domains.add(value)
                except Exception:
                    continue

            lowered = data.lower()

            for keyword, reason in SUSPICIOUS_KEYWORDS.items():
                if keyword in lowered:
                    suspicious_strings.append(
                        {
                            "keyword": keyword.decode(
                                "ascii",
                                errors="ignore",
                            ),
                            "reason": reason,
                            "file": info.filename,
                        }
                    )

            for candidate in BASE64_RE.findall(data):
                decoded = _decode_base64_candidate(candidate)

                if decoded:
                    decoded_strings.append(decoded)

    suspicious_urls: list[dict[str, Any]] = []

    for url in sorted(urls):
        lowered = url.lower()

        indicators: list[str] = []

        if any(
            domain in lowered
            for domain in SUSPICIOUS_DOMAIN_TERMS
        ):
            indicators.append("URL shortener")

        if any(
            tld in lowered
            for tld in SUSPICIOUS_TLDS
        ):
            indicators.append("suspicious TLD")

        if "@" in lowered:
            indicators.append("embedded @ character")

        if "%" in lowered:
            indicators.append("percent encoding")

        if indicators:
            suspicious_urls.append(
                {
                    "url": url,
                    "indicators": indicators,
                }
            )

    suspicious_domains = sorted(
        {
            domain
            for domain in domains
            if any(
                domain.endswith(tld)
                for tld in SUSPICIOUS_TLDS
            )
            or domain in SUSPICIOUS_DOMAIN_TERMS
        }
    )

    return {
        "status": "COMPLETED",
        "analyzed_files": analyzed_files,
        "url_count": len(urls),
        "urls": sorted(urls),
        "ip_address_count": len(ip_addresses),
        "ip_addresses": sorted(ip_addresses),
        "domain_count": len(domains),
        "domains": sorted(domains),
        "suspicious_urls": suspicious_urls,
        "suspicious_domains": suspicious_domains,
        "suspicious_string_count": len(suspicious_strings),
        "suspicious_strings": suspicious_strings,
        "base64_decoded_count": len(decoded_strings),
        "base64_decoded_strings": sorted(
            set(decoded_strings)
        )[:100],
    }
