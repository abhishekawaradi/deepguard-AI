"""Offline IP address and network indicator inspection."""

from __future__ import annotations

import ipaddress
from typing import Any


def evaluate_ip_indicator(host: str, port: int | None = None) -> dict[str, Any]:
    """Classify IP literals, private/loopback SSRF targets, and non-standard web ports."""
    candidate = (host or "").strip("[] ")
    signals: list[dict[str, Any]] = []
    points = 0.0
    is_ip = False
    ip_scope = "hostname"

    try:
        ip_obj = ipaddress.ip_address(candidate)
        is_ip = True
        points += 25.0
        if ip_obj.is_loopback or ip_obj.is_private or ip_obj.is_link_local or ip_obj.is_reserved:
            ip_scope = "non_public_ip"
            points += 20.0
            signals.append({
                "indicator": "internal_or_reserved_ip_literal",
                "severity": "HIGH",
                "description": f"Target references a non-public/reserved IP address ({candidate}), raising SSRF or local-pivot risk.",
            })
        else:
            ip_scope = "public_ip_literal"
            signals.append({
                "indicator": "raw_public_ip_url",
                "severity": "MEDIUM",
                "description": f"Target uses raw IP literal ({candidate}) instead of a verifiable domain name.",
            })
    except ValueError:
        pass

    if port is not None and port not in {80, 443}:
        points += 12.0
        signals.append({
            "indicator": "non_standard_port",
            "severity": "MEDIUM",
            "description": f"Target specifies non-standard HTTP(S) port {port}.",
        })

    return {
        "is_ip_literal": is_ip,
        "ip_scope": ip_scope,
        "port": port,
        "signals": signals,
        "risk_points": min(60.0, points),
    }
