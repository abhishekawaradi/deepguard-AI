from __future__ import annotations

from typing import Any


def _clamp(value: float, minimum: float = 0.0, maximum: float = 100.0) -> float:
    return max(minimum, min(maximum, value))


def _add_finding(
    findings: list[dict[str, Any]],
    category: str,
    indicator: str,
    points: float,
    reason: str,
) -> None:
    findings.append(
        {
            "category": category,
            "indicator": indicator,
            "points": round(points, 2),
            "reason": reason,
        }
    )


def calculate_apk_risk(
    metadata: dict[str, Any],
    structure: dict[str, Any],
    manifest: dict[str, Any],
    permissions: dict[str, Any],
    strings: dict[str, Any],
    dex: dict[str, Any],
    certificate: dict[str, Any],
) -> dict[str, Any]:
    """
    Calculate an explainable static APK risk score.

    This is a heuristic forensic indicator engine.
    The result is NOT proof that an APK is malicious.
    """

    findings: list[dict[str, Any]] = []

    # ---------------------------------------------------------
    # Permission indicators
    # ---------------------------------------------------------

    severity_counts = permissions.get(
        "severity_counts",
        {},
    )

    critical_permissions = int(
        severity_counts.get("critical", 0)
    )

    high_permissions = int(
        severity_counts.get("high", 0)
    )

    medium_permissions = int(
        severity_counts.get("medium", 0)
    )

    if critical_permissions:
        _add_finding(
            findings,
            "Permissions",
            "Critical permissions declared",
            min(25.0, critical_permissions * 8.0),
            "The application requests permissions that can provide extensive device control or package-management capabilities.",
        )

    if high_permissions:
        _add_finding(
            findings,
            "Permissions",
            "High-risk permissions declared",
            min(18.0, high_permissions * 4.0),
            "The application requests permissions that can expose sensitive information or perform potentially high-impact actions.",
        )

    if medium_permissions >= 3:
        _add_finding(
            findings,
            "Permissions",
            "Multiple sensitive permissions",
            min(10.0, medium_permissions * 1.5),
            "Several sensitive capabilities are requested simultaneously.",
        )

    # ---------------------------------------------------------
    # Exported components
    # ---------------------------------------------------------

    exported_activities = len(
        manifest.get(
            "exported_activities",
            [],
        )
    )

    exported_services = len(
        manifest.get(
            "exported_services",
            [],
        )
    )

    exported_receivers = len(
        manifest.get(
            "exported_receivers",
            [],
        )
    )

    exported_providers = len(
        manifest.get(
            "exported_providers",
            [],
        )
    )

    exported_total = (
        exported_activities
        + exported_services
        + exported_receivers
        + exported_providers
    )

    if exported_total:
        _add_finding(
            findings,
            "Manifest",
            "Exported application components",
            min(12.0, exported_total * 1.5),
            "Exported components may be accessible to other applications and therefore increase the externally reachable attack surface.",
        )

    if exported_services:
        _add_finding(
            findings,
            "Manifest",
            "Exported services detected",
            min(8.0, exported_services * 2.0),
            "Exported services can provide externally reachable application functionality.",
        )

    if exported_receivers:
        _add_finding(
            findings,
            "Manifest",
            "Exported broadcast receivers detected",
            min(6.0, exported_receivers * 1.5),
            "Exported broadcast receivers can respond to broadcasts from outside the application.",
        )

    # ---------------------------------------------------------
    # Embedded network indicators
    # ---------------------------------------------------------

    url_count = int(
        strings.get(
            "url_count",
            0,
        )
    )

    ip_count = int(
        strings.get(
            "ip_address_count",
            0,
        )
    )

    suspicious_url_count = len(
        strings.get(
            "suspicious_urls",
            [],
        )
    )

    suspicious_domain_count = len(
        strings.get(
            "suspicious_domains",
            [],
        )
    )

    if suspicious_url_count:
        _add_finding(
            findings,
            "Network",
            "Suspicious embedded URLs",
            min(15.0, suspicious_url_count * 5.0),
            "Static strings contain URLs with indicators such as URL-shortening services, suspicious TLDs, or unusual URL structure.",
        )

    if suspicious_domain_count:
        _add_finding(
            findings,
            "Network",
            "Suspicious embedded domains",
            min(10.0, suspicious_domain_count * 3.0),
            "Static strings contain domains associated with suspicious structural characteristics.",
        )

    if ip_count >= 3:
        _add_finding(
            findings,
            "Network",
            "Multiple embedded IP addresses",
            min(8.0, ip_count * 1.5),
            "Multiple raw IP addresses were found inside static APK content.",
        )

    if url_count >= 10:
        _add_finding(
            findings,
            "Network",
            "Large number of embedded URLs",
            5.0,
            "The APK contains a relatively large number of embedded web addresses.",
        )

    # ---------------------------------------------------------
    # Suspicious strings
    # ---------------------------------------------------------

    suspicious_string_count = int(
        strings.get(
            "suspicious_string_count",
            0,
        )
    )

    if suspicious_string_count:
        _add_finding(
            findings,
            "Strings",
            "Suspicious static strings",
            min(
                12.0,
                suspicious_string_count * 2.0,
            ),
            "Static content contains keywords associated with credentials, command execution, dynamic loading, or security-sensitive behavior.",
        )

    base64_count = int(
        strings.get(
            "base64_decoded_count",
            0,
        )
    )

    if base64_count:
        _add_finding(
            findings,
            "Strings",
            "Encoded printable content",
            min(6.0, base64_count * 1.0),
            "Base64-like strings decoded into printable content during static inspection.",
        )

    # ---------------------------------------------------------
    # DEX indicators
    # ---------------------------------------------------------

    dex_findings = dex.get(
        "findings",
        [],
    )

    dex_score = float(
        dex.get(
            "dex_risk_score",
            0,
        )
    )

    if dex_findings:
        _add_finding(
            findings,
            "DEX",
            "Suspicious API references",
            min(20.0, dex_score),
            "DEX analysis identified API/class references associated with command execution, dynamic loading, reflection, native loading, accessibility, or other security-sensitive capabilities.",
        )

    dex_file_count = int(
        dex.get(
            "dex_file_count",
            0,
        )
    )

    if dex_file_count >= 3:
        _add_finding(
            findings,
            "DEX",
            "Multiple DEX files",
            4.0,
            "The APK contains multiple DEX files, which can be legitimate but may also indicate a large or heavily modularized application.",
        )

    # ---------------------------------------------------------
    # Native libraries
    # ---------------------------------------------------------

    native_libraries = structure.get(
        "native_libraries",
        [],
    )

    if native_libraries:
        _add_finding(
            findings,
            "Native Code",
            "Native shared libraries",
            min(
                8.0,
                len(native_libraries) * 1.5,
            ),
            "The APK contains native shared libraries. Native code can be legitimate but is harder to inspect statically than ordinary application code.",
        )

    # ---------------------------------------------------------
    # Certificate indicators
    # ---------------------------------------------------------

    if certificate.get(
        "has_debug_or_test_indicator",
        False,
    ):
        _add_finding(
            findings,
            "Certificate",
            "Debug/test signing indicator",
            8.0,
            "Certificate metadata contains indicators associated with debug or test signing.",
        )

    # ---------------------------------------------------------
    # SDK indicators
    # ---------------------------------------------------------

    target_sdk_raw = metadata.get(
        "target_sdk"
    )

    try:
        target_sdk = int(
            target_sdk_raw
        )
    except Exception:
        target_sdk = None

    if target_sdk is not None and target_sdk < 26:
        _add_finding(
            findings,
            "Platform",
            "Low target Android SDK",
            5.0,
            "The application targets an older Android API level and may lack newer platform security protections.",
        )

    # ---------------------------------------------------------
    # Final score
    # ---------------------------------------------------------

    raw_score = sum(
        float(item["points"])
        for item in findings
    )

    risk_score = round(
        _clamp(raw_score),
        2,
    )

    if risk_score >= 70:
        risk_level = "HIGH"
        prediction = "SUSPICIOUS"
    elif risk_score >= 45:
        risk_level = "MODERATE"
        prediction = "SUSPICIOUS"
    elif risk_score >= 20:
        risk_level = "LOW"
        prediction = "LOW_RISK"
    else:
        risk_level = "MINIMAL"
        prediction = "LOW_RISK"

    findings.sort(
        key=lambda item: (
            -float(item["points"]),
            item["category"],
            item["indicator"],
        )
    )

    total_indicators = len(findings)

    if risk_score >= 70:
        summary = (
            "The APK contains multiple high-impact static indicators "
            "that warrant detailed forensic review."
        )
    elif risk_score >= 45:
        summary = (
            "The APK contains several static indicators that warrant "
            "additional forensic investigation."
        )
    elif risk_score >= 20:
        summary = (
            "The APK contains some security-relevant indicators, "
            "but the static evidence is limited."
        )
    else:
        summary = (
            "The static analyzer found relatively few security-relevant "
            "indicators."
        )

    return {
        "score": risk_score,
        "risk_level": risk_level,
        "prediction": prediction,
        "summary": summary,
        "indicator_count": total_indicators,
        "findings": findings,
        "calibrated": False,
        "analysis_type": "STATIC_APK_FORENSICS",
        "important_note": (
            "This heuristic score is an explainable forensic indicator, "
            "not proof that the APK is malicious. Static analysis alone "
            "cannot establish malicious intent."
        ),
    }
