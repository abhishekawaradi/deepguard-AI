from __future__ import annotations

from typing import Any

from androguard.core.apk import APK


def _certificate_summary(certificate: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}

    for attribute in (
        "serial_number",
        "issuer",
        "subject",
        "hash_algo",
        "signature_algo",
        "validity",
    ):
        try:
            value = getattr(
                certificate,
                attribute,
                None,
            )

            if value is not None:
                result[attribute] = str(value)
        except Exception:
            continue

    for method_name, output_key in (
        ("sha256", "sha256"),
        ("sha1", "sha1"),
        ("md5", "md5"),
    ):
        try:
            method = getattr(
                certificate,
                method_name,
                None,
            )

            if callable(method):
                result[output_key] = str(
                    method()
                )
        except Exception:
            continue

    return result


def analyze_certificate(apk: APK) -> dict[str, Any]:
    """
    Extract APK signing/certificate metadata.

    This is static inspection only.
    """

    certificates: list[dict[str, Any]] = []

    try:
        certificate_objects = apk.get_certificates_der_v2()
    except Exception:
        certificate_objects = []

    if not certificate_objects:
        try:
            certificate_objects = apk.get_certificates()
        except Exception:
            certificate_objects = []

    for certificate in certificate_objects or []:
        try:
            summary = _certificate_summary(
                certificate
            )

            if summary:
                certificates.append(summary)

        except Exception:
            continue

    # APKs containing common debug/test certificate
    # indicators are worth flagging as forensic evidence,
    # but this is NOT itself proof of maliciousness.
    debug_indicators: list[str] = []

    for certificate in certificates:
        text = str(certificate).lower()

        if "androiddebugkey" in text:
            debug_indicators.append(
                "Android debug-key indicator detected."
            )

        if "android" in text and "debug" in text:
            debug_indicators.append(
                "Certificate metadata contains Android/debug indicators."
            )

        if "test" in text:
            debug_indicators.append(
                "Certificate metadata contains a test indicator."
            )

    debug_indicators = sorted(
        set(debug_indicators)
    )

    return {
        "status": "COMPLETED",
        "certificate_count": len(certificates),
        "certificates": certificates,
        "debug_or_test_indicators": debug_indicators,
        "has_debug_or_test_indicator": bool(
            debug_indicators
        ),
    }
