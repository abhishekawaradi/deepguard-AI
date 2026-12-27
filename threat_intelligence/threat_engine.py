"""Unified offline Threat Intelligence Engine for DeepGuard AI."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from threat_intelligence.domain_reputation import evaluate_domain_reputation
from threat_intelligence.ip_reputation import evaluate_ip_indicator
from threat_intelligence.malicious_urls import inspect_url_signatures
from threat_intelligence.phishing_feeds import get_feed_metadata
from threat_intelligence.scam_database import match_scam_taxonomies


def analyze_threat_intelligence(
    *,
    urls: list[str] | None = None,
    text: str | None = None,
    qr_codes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Correlate URLs, domains, QR payloads, and text against offline threat-intel rules.

    Note: This engine performs local deterministic inspection only (no external network
    queries) and returns heuristic threat-intelligence indicators, not live external reputation.
    """
    unique_urls: list[str] = []
    for raw in (urls or []):
        cleaned = str(raw or "").strip()
        if cleaned and cleaned not in unique_urls:
            unique_urls.append(cleaned)

    url_assessments: list[dict[str, Any]] = []
    all_signals: list[dict[str, Any]] = []
    spoofed_brands: set[str] = set()
    mitre_techniques: set[str] = set()
    max_url_score = 0.0

    for url in unique_urls[:25]:
        normalized = url if "://" in url else f"https://{url}"
        parsed = urlparse(normalized)
        host = (parsed.hostname or "").lower()
        try:
            port = parsed.port
        except ValueError:
            port = None

        domain_rep = evaluate_domain_reputation(host)
        ip_rep = evaluate_ip_indicator(host, port=port)
        sig_rep = inspect_url_signatures(normalized)

        combined_points = min(100.0, domain_rep["risk_points"] + ip_rep["risk_points"] + sig_rep["risk_points"])
        max_url_score = max(max_url_score, combined_points)
        spoofed_brands.update(domain_rep.get("brand_targets", []))

        combined_signals = domain_rep["signals"] + ip_rep["signals"] + sig_rep["signals"]
        for sig in combined_signals:
            if sig.get("mitre_attack"):
                mitre_techniques.add(sig["mitre_attack"])
            all_signals.append({**sig, "target": normalized})

        url_assessments.append({
            "url": normalized,
            "hostname": host,
            "registrable_domain": domain_rep.get("registrable_domain"),
            "brand_targets": domain_rep.get("brand_targets", []),
            "heuristic_threat_score": round(combined_points, 2),
            "signals": combined_signals,
        })

    combined_text = text or ""
    if qr_codes:
        qr_text = "\n".join(str(item.get("payload", "")) for item in qr_codes if isinstance(item, dict))
        combined_text = f"{combined_text}\n{qr_text}".strip()

    taxonomy_matches = match_scam_taxonomies(combined_text)
    for match in taxonomy_matches:
        if match.get("mitre_attack"):
            mitre_techniques.add(match["mitre_attack"])

    taxonomy_points = min(60.0, len(taxonomy_matches) * 22.0)
    qr_bonus = 20.0 if any(isinstance(q, dict) and q.get("payload_type") == "UPI_PAYMENT_INTENT" for q in (qr_codes or [])) else 0.0
    combined_signal_score = max(
        max_url_score + (min(25.0, taxonomy_points * 0.5) if max_url_score > 0 else 0.0),
        taxonomy_points + qr_bonus,
    )
    overall_heuristic_score = round(min(100.0, combined_signal_score), 2)

    if overall_heuristic_score >= 65:
        threat_tier = "HIGH"
    elif overall_heuristic_score >= 30:
        threat_tier = "MODERATE"
    elif all_signals or taxonomy_matches:
        threat_tier = "LOW"
    else:
        threat_tier = "NONE_DETECTED"

    return {
        "engine_mode": "OFFLINE_HEURISTIC_AND_TAXONOMY_INTEL",
        "feed_metadata": get_feed_metadata(),
        "threat_tier": threat_tier,
        "heuristic_threat_score": overall_heuristic_score,
        "urls_inspected": len(url_assessments),
        "url_assessments": url_assessments,
        "spoofed_brands": sorted(spoofed_brands),
        "scam_taxonomies": taxonomy_matches,
        "mitre_attack_techniques": sorted(mitre_techniques),
        "signals": all_signals,
        "calibrated": False,
        "disclaimer": (
            "Threat intelligence outputs are deterministic offline heuristic and taxonomy matches. "
            "No external network fetch, live DNS/WHOIS query, or third-party blocklist lookup was performed."
        ),
    }
