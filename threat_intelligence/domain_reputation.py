"""Offline domain reputation, IDN homograph, and brand-typosquatting intelligence."""

from __future__ import annotations

import re
import unicodedata
from typing import Any


PROTECTED_BRANDS: dict[str, tuple[str, ...]] = {
    "paypal": ("paypal.com",),
    "google": ("google.com", "accounts.google.com", "gmail.com"),
    "microsoft": ("microsoft.com", "live.com", "office.com", "outlook.com"),
    "apple": ("apple.com", "icloud.com"),
    "amazon": ("amazon.com", "amazon.in"),
    "whatsapp": ("whatsapp.com", "wa.me"),
    "meta": ("facebook.com", "instagram.com", "meta.com"),
    "netflix": ("netflix.com",),
    "sbi": ("sbi.co.in", "onlinesbi.sbi"),
    "hdfcbank": ("hdfcbank.com",),
    "icicibank": ("icicibank.com",),
    "axisbank": ("axisbank.com",),
    "paytm": ("paytm.com",),
    "phonepe": ("phonepe.com",),
    "razorpay": ("razorpay.com",),
    "npci": ("npci.org.in",),
    "binance": ("binance.com",),
    "coinbase": ("coinbase.com",),
}

HIGH_RISK_TLDS = {
    "zip", "mov", "click", "top", "xyz", "tk", "ml", "ga", "cf", "gq",
    "work", "country", "download", "stream", "cfd", "sbs", "icu", "buzz",
}

CONFUSABLE_MAP = str.maketrans({
    "0": "o",
    "1": "l",
    "3": "e",
    "4": "a",
    "5": "s",
    "7": "t",
    "@": "a",
    "$": "s",
    # Common Cyrillic homoglyphs
    "а": "a",
    "е": "e",
    "о": "o",
    "р": "p",
    "с": "c",
    "у": "y",
    "х": "x",
    "і": "i",
    "ј": "j",
    "ӏ": "l",
})


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ch_a in enumerate(a, start=1):
        curr = [i]
        for j, ch_b in enumerate(b, start=1):
            cost = 0 if ch_a == ch_b else 1
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def _has_mixed_scripts(label: str) -> bool:
    scripts = set()
    for ch in label:
        if not ch.isalpha():
            continue
        name = unicodedata.name(ch, "")
        if "LATIN" in name:
            scripts.add("LATIN")
        elif "CYRILLIC" in name:
            scripts.add("CYRILLIC")
        elif "GREEK" in name:
            scripts.add("GREEK")
        else:
            scripts.add("OTHER")
    return len(scripts) > 1 or ("CYRILLIC" in scripts) or ("GREEK" in scripts)


def evaluate_domain_reputation(hostname: str) -> dict[str, Any]:
    """Inspect a domain locally for punycode, homograph spoofing, typosquatting, and risky TLDs."""
    host = (hostname or "").strip().lower().rstrip(".")
    if not host:
        return {"hostname": "", "signals": [], "brand_targets": [], "risk_points": 0.0}

    decoded_host = host
    if "xn--" in host:
        try:
            decoded_host = host.encode("ascii").decode("idna").lower()
        except Exception:
            decoded_host = host

    labels = [part for part in host.split(".") if part]
    tld = labels[-1] if labels else ""
    registrable = ".".join(labels[-2:]) if len(labels) >= 2 else host
    sld = labels[-2] if len(labels) >= 2 else host
    decoded_labels = [part for part in decoded_host.split(".") if part]
    decoded_sld = decoded_labels[-2] if len(decoded_labels) >= 2 else decoded_host

    signals: list[dict[str, Any]] = []
    brand_targets: list[str] = []
    points = 0.0

    if any(part.startswith("xn--") for part in labels):
        points += 25.0
        signals.append({
            "indicator": "punycode_idn_domain",
            "severity": "HIGH",
            "description": f"Domain '{host}' uses Punycode (xn--), a common vector for IDN homograph phishing.",
            "mitre_attack": "T1566.002",
        })

    if _has_mixed_scripts(decoded_host):
        points += 35.0
        signals.append({
            "indicator": "unicode_homograph_script",
            "severity": "CRITICAL",
            "description": f"Domain '{host}' ({decoded_host}) contains non-Latin or mixed Unicode script characters.",
            "mitre_attack": "T1656",
        })

    if tld in HIGH_RISK_TLDS:
        points += 15.0
        signals.append({
            "indicator": "high_risk_tld",
            "severity": "MEDIUM",
            "description": f"Top-level domain '.{tld}' has elevated phishing/abuse prevalence in threat feeds.",
        })

    if len(labels) >= 4:
        points += 10.0
        signals.append({
            "indicator": "excessive_subdomain_nesting",
            "severity": "MEDIUM",
            "description": f"Hostname has {len(labels)} labels, commonly used to disguise the registrable domain '{registrable}'.",
        })

    skeleton_sld = re.sub(r"[^a-z]", "", decoded_sld.translate(CONFUSABLE_MAP))
    skeleton_host = re.sub(r"[^a-z.]", "", decoded_host.translate(CONFUSABLE_MAP))

    for brand, official_domains in PROTECTED_BRANDS.items():
        if any(host == dom or host.endswith(f".{dom}") for dom in official_domains):
            continue

        matched_spoof = False
        reason = ""
        if brand in skeleton_host:
            matched_spoof = True
            reason = f"Domain embeds impersonated brand keyword '{brand}' outside official domains ({', '.join(official_domains)})."
        elif len(brand) >= 5 and skeleton_sld and _levenshtein(skeleton_sld, brand) <= 1:
            matched_spoof = True
            reason = f"Second-level label '{sld}' is within edit-distance 1 (typosquatting/homoglyph) of '{brand}'."

        if matched_spoof:
            brand_targets.append(brand)
            points += 30.0
            signals.append({
                "indicator": "brand_typosquatting_or_impersonation",
                "severity": "HIGH",
                "brand": brand,
                "official_domains": list(official_domains),
                "description": reason,
                "mitre_attack": "T1656",
            })

    return {
        "hostname": host,
        "registrable_domain": registrable,
        "tld": tld,
        "brand_targets": brand_targets,
        "signals": signals,
        "risk_points": min(100.0, points),
    }
