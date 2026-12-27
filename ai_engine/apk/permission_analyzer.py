from __future__ import annotations

from typing import Any

from androguard.core.apk import APK


PERMISSION_CATEGORIES: dict[str, dict[str, Any]] = {
    "android.permission.READ_SMS": {
        "category": "Sensitive",
        "severity": "HIGH",
        "reason": "Can read SMS messages, which may expose authentication codes and private communications.",
    },
    "android.permission.RECEIVE_SMS": {
        "category": "Sensitive",
        "severity": "HIGH",
        "reason": "Can receive SMS messages and may be abused for interception of verification messages.",
    },
    "android.permission.SEND_SMS": {
        "category": "High Risk",
        "severity": "HIGH",
        "reason": "Can send SMS messages and may create unauthorized charges or communication.",
    },
    "android.permission.RECORD_AUDIO": {
        "category": "Sensitive",
        "severity": "MEDIUM",
        "reason": "Provides microphone access and may capture audio.",
    },
    "android.permission.CAMERA": {
        "category": "Sensitive",
        "severity": "MEDIUM",
        "reason": "Provides camera access and may capture images or video.",
    },
    "android.permission.READ_CONTACTS": {
        "category": "Sensitive",
        "severity": "MEDIUM",
        "reason": "Can access the device contact database.",
    },
    "android.permission.WRITE_CONTACTS": {
        "category": "Sensitive",
        "severity": "MEDIUM",
        "reason": "Can modify the device contact database.",
    },
    "android.permission.READ_CALL_LOG": {
        "category": "Sensitive",
        "severity": "HIGH",
        "reason": "Can access call history and communication metadata.",
    },
    "android.permission.WRITE_CALL_LOG": {
        "category": "High Risk",
        "severity": "HIGH",
        "reason": "Can modify call history.",
    },
    "android.permission.READ_PHONE_STATE": {
        "category": "Sensitive",
        "severity": "MEDIUM",
        "reason": "Can access certain device and telephony state information.",
    },
    "android.permission.ACCESS_FINE_LOCATION": {
        "category": "Sensitive",
        "severity": "MEDIUM",
        "reason": "Provides precise location access.",
    },
    "android.permission.ACCESS_COARSE_LOCATION": {
        "category": "Sensitive",
        "severity": "LOW",
        "reason": "Provides approximate location access.",
    },
    "android.permission.ACCESS_BACKGROUND_LOCATION": {
        "category": "High Risk",
        "severity": "HIGH",
        "reason": "Allows location access while the application is running in the background.",
    },
    "android.permission.READ_EXTERNAL_STORAGE": {
        "category": "Sensitive",
        "severity": "MEDIUM",
        "reason": "Can read files from external storage on supported Android versions.",
    },
    "android.permission.WRITE_EXTERNAL_STORAGE": {
        "category": "High Risk",
        "severity": "HIGH",
        "reason": "Can modify files in external storage on supported Android versions.",
    },
    "android.permission.MANAGE_EXTERNAL_STORAGE": {
        "category": "Critical",
        "severity": "CRITICAL",
        "reason": "Provides broad access to shared external storage.",
    },
    "android.permission.SYSTEM_ALERT_WINDOW": {
        "category": "Critical",
        "severity": "CRITICAL",
        "reason": "Allows the application to draw overlays above other applications.",
    },
    "android.permission.REQUEST_INSTALL_PACKAGES": {
        "category": "Critical",
        "severity": "CRITICAL",
        "reason": "Allows the application to request installation of other packages.",
    },
    "android.permission.REQUEST_DELETE_PACKAGES": {
        "category": "Critical",
        "severity": "CRITICAL",
        "reason": "Allows the application to request deletion of packages.",
    },
    "android.permission.RECEIVE_BOOT_COMPLETED": {
        "category": "Sensitive",
        "severity": "MEDIUM",
        "reason": "Allows execution-related behavior to be triggered after device boot.",
    },
    "android.permission.FOREGROUND_SERVICE": {
        "category": "Sensitive",
        "severity": "LOW",
        "reason": "Allows use of foreground services.",
    },
    "android.permission.BIND_ACCESSIBILITY_SERVICE": {
        "category": "Critical",
        "severity": "CRITICAL",
        "reason": "Accessibility-service capability can provide extensive interaction with device UI.",
    },
    "android.permission.PACKAGE_USAGE_STATS": {
        "category": "High Risk",
        "severity": "HIGH",
        "reason": "Can provide information about application usage.",
    },
    "android.permission.QUERY_ALL_PACKAGES": {
        "category": "High Risk",
        "severity": "HIGH",
        "reason": "Allows broad visibility into installed packages.",
    },
    "android.permission.BLUETOOTH_CONNECT": {
        "category": "Sensitive",
        "severity": "MEDIUM",
        "reason": "Allows interaction with paired Bluetooth devices on supported Android versions.",
    },
    "android.permission.BLUETOOTH_SCAN": {
        "category": "Sensitive",
        "severity": "MEDIUM",
        "reason": "Allows Bluetooth device scanning on supported Android versions.",
    },
    "android.permission.NFC": {
        "category": "Sensitive",
        "severity": "LOW",
        "reason": "Allows NFC communication.",
    },
}


def _severity_score(severity: str) -> int:
    return {
        "LOW": 1,
        "MEDIUM": 3,
        "HIGH": 6,
        "CRITICAL": 10,
    }.get(severity.upper(), 0)


def analyze_permissions(
    apk: APK,
    manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Analyze declared Android permissions and produce explainable
    static risk indicators.
    """

    try:
        raw_permissions = apk.get_permissions() or []
    except Exception:
        raw_permissions = []

    permissions = sorted(
        {
            str(permission)
            for permission in raw_permissions
            if permission
        }
    )

    findings: list[dict[str, Any]] = []
    normal_permissions: list[str] = []
    unknown_permissions: list[str] = []

    total_score = 0

    for permission in permissions:
        definition = PERMISSION_CATEGORIES.get(permission)

        if definition is None:
            unknown_permissions.append(permission)
            normal_permissions.append(permission)
            continue

        severity = str(definition["severity"])
        score = _severity_score(severity)

        finding = {
            "permission": permission,
            "category": definition["category"],
            "severity": severity,
            "score": score,
            "reason": definition["reason"],
        }

        findings.append(finding)
        total_score += score

    critical_count = sum(
        1 for item in findings
        if item["severity"] == "CRITICAL"
    )

    high_count = sum(
        1 for item in findings
        if item["severity"] == "HIGH"
    )

    medium_count = sum(
        1 for item in findings
        if item["severity"] == "MEDIUM"
    )

    low_count = sum(
        1 for item in findings
        if item["severity"] == "LOW"
    )

    return {
        "status": "COMPLETED",
        "permission_count": len(permissions),
        "permissions": permissions,
        "findings": findings,
        "unknown_permissions": unknown_permissions,
        "severity_counts": {
            "critical": critical_count,
            "high": high_count,
            "medium": medium_count,
            "low": low_count,
        },
        "permission_risk_score": total_score,
        "highest_severity": (
            "CRITICAL"
            if critical_count
            else "HIGH"
            if high_count
            else "MEDIUM"
            if medium_count
            else "LOW"
            if low_count
            else "NONE"
        ),
    }
