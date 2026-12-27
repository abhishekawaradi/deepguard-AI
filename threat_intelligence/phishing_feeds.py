"""Offline phishing-pattern feed definitions (extensible local IOC catalog)."""

from __future__ import annotations

from typing import Any


LOCAL_PHISHING_FEED_METADATA = {
    "feed_mode": "OFFLINE_LOCAL_SIGNATURES",
    "network_lookup_performed": False,
    "mitre_techniques_covered": [
        "T1566.002 (Spearphishing Link)",
        "T1566.003 (Spearphishing via Service)",
        "T1656 (Impersonation)",
        "T1204.002 (Malicious File)",
        "T1056 (Input Capture / OTP Theft)",
    ],
}


def get_feed_metadata() -> dict[str, Any]:
    return dict(LOCAL_PHISHING_FEED_METADATA)
