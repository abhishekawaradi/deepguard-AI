from __future__ import annotations

from pathlib import Path
from typing import Any

from androguard.core.apk import APK
from androguard.core.dex import DEX


SUSPICIOUS_API_PATTERNS = {
    "Runtime.exec": {
        "severity": "HIGH",
        "reason": "Runtime command execution API reference detected.",
    },
    "ProcessBuilder": {
        "severity": "HIGH",
        "reason": "Process creation API reference detected.",
    },
    "DexClassLoader": {
        "severity": "HIGH",
        "reason": "Dynamic DEX/class loading capability detected.",
    },
    "PathClassLoader": {
        "severity": "MEDIUM",
        "reason": "Dynamic class loading capability detected.",
    },
    "Class.forName": {
        "severity": "MEDIUM",
        "reason": "Reflection-based class loading reference detected.",
    },
    "java.lang.reflect": {
        "severity": "MEDIUM",
        "reason": "Java reflection API reference detected.",
    },
    "Cipher": {
        "severity": "LOW",
        "reason": "Cryptographic API reference detected.",
    },
    "SecretKeySpec": {
        "severity": "LOW",
        "reason": "Symmetric-key cryptography reference detected.",
    },
    "Base64": {
        "severity": "LOW",
        "reason": "Base64 encoding/decoding reference detected.",
    },
    "WebView": {
        "severity": "LOW",
        "reason": "Embedded web rendering capability detected.",
    },
    "loadLibrary": {
        "severity": "MEDIUM",
        "reason": "Native library loading reference detected.",
    },
    "AccessibilityService": {
        "severity": "HIGH",
        "reason": "Accessibility-service functionality reference detected.",
    },
}


def _score_for_severity(severity: str) -> int:
    return {
        "LOW": 1,
        "MEDIUM": 3,
        "HIGH": 6,
        "CRITICAL": 10,
    }.get(severity.upper(), 0)


def _safe_count(value: Any) -> int:
    try:
        return int(value)
    except Exception:
        return 0


def _analyze_single_dex(
    dex_bytes: bytes,
    dex_name: str,
) -> dict[str, Any]:
    """
    Parse one DEX file without creating an Androguard
    cross-reference graph.

    This keeps APK static analysis substantially faster.
    """

    try:
        dex = DEX(dex_bytes)
    except Exception as exc:
        return {
            "status": "PARTIAL",
            "dex_file": dex_name,
            "class_count": 0,
            "method_count": 0,
            "string_count": 0,
            "findings": [],
            "error": str(exc),
        }

    try:
        classes = dex.get_classes()
        class_count = _safe_count(len(classes))
    except Exception:
        classes = []
        class_count = 0

    try:
        methods = dex.get_methods()
        method_count = _safe_count(len(methods))
    except Exception:
        methods = []
        method_count = 0

    try:
        strings = dex.get_strings()
        string_count = _safe_count(len(strings))
    except Exception:
        strings = []
        string_count = 0

    searchable_values: list[str] = []

    try:
        for value in strings:
            searchable_values.append(str(value))
    except Exception:
        pass

    try:
        for method in methods:
            searchable_values.append(str(method))
    except Exception:
        pass

    searchable_text = "\n".join(
        searchable_values
    ).lower()

    findings: list[dict[str, Any]] = []

    for pattern, definition in SUSPICIOUS_API_PATTERNS.items():
        if pattern.lower() in searchable_text:
            severity = str(definition["severity"])

            findings.append(
                {
                    "indicator": pattern,
                    "severity": severity,
                    "score": _score_for_severity(severity),
                    "reason": definition["reason"],
                    "dex_file": dex_name,
                }
            )

    return {
        "status": "COMPLETED",
        "dex_file": dex_name,
        "class_count": class_count,
        "method_count": method_count,
        "string_count": string_count,
        "findings": findings,
    }


def analyze_dex(
    apk_path: str | Path,
    structure: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Perform bounded static DEX analysis.

    Important:
    - APK code is never executed.
    - No XREF graph is generated.
    - No application is installed or launched.
    """

    path = Path(apk_path)

    try:
        apk = APK(str(path))
        dex_blobs = list(apk.get_all_dex())
    except Exception as exc:
        return {
            "status": "PARTIAL",
            "dex_file_count": 0,
            "dex_files": [],
            "class_count": 0,
            "method_count": 0,
            "string_count": 0,
            "findings": [],
            "dex_risk_score": 0,
            "error": str(exc),
            "analysis_engine": "Androguard DEX parser without XREF",
        }

    if not dex_blobs:
        return {
            "status": "COMPLETED",
            "dex_file_count": 0,
            "dex_files": [],
            "class_count": 0,
            "method_count": 0,
            "string_count": 0,
            "findings": [],
            "dex_risk_score": 0,
            "analysis_engine": "Androguard DEX parser without XREF",
        }

    results: list[dict[str, Any]] = []
    all_findings: list[dict[str, Any]] = []

    total_classes = 0
    total_methods = 0
    total_strings = 0

    for index, dex_bytes in enumerate(dex_blobs, start=1):
        dex_name = f"classes{'' if index == 1 else index}.dex"

        result = _analyze_single_dex(
            dex_bytes,
            dex_name,
        )

        results.append(result)

        total_classes += int(
            result.get("class_count", 0)
        )

        total_methods += int(
            result.get("method_count", 0)
        )

        total_strings += int(
            result.get("string_count", 0)
        )

        all_findings.extend(
            result.get("findings", [])
        )

    unique_findings: dict[str, dict[str, Any]] = {}

    for finding in all_findings:
        key = (
            f"{finding.get('indicator')}::"
            f"{finding.get('dex_file')}"
        )
        unique_findings[key] = finding

    findings = sorted(
        unique_findings.values(),
        key=lambda item: (
            -int(item.get("score", 0)),
            str(item.get("indicator", "")),
        ),
    )

    dex_risk_score = sum(
        int(item.get("score", 0))
        for item in findings
    )

    return {
        "status": "COMPLETED",
        "dex_file_count": len(dex_blobs),
        "dex_files": [
            result.get("dex_file")
            for result in results
        ],
        "class_count": total_classes,
        "method_count": total_methods,
        "string_count": total_strings,
        "findings": findings,
        "dex_risk_score": dex_risk_score,
        "per_dex": results,
        "analysis_engine": "Androguard DEX parser without XREF",
    }
