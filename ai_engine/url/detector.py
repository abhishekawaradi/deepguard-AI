from __future__ import annotations

import ipaddress
import math
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlparse


SUSPICIOUS_KEYWORDS = {
    "login",
    "signin",
    "verify",
    "verification",
    "account",
    "update",
    "secure",
    "security",
    "password",
    "credential",
    "wallet",
    "payment",
    "invoice",
    "bank",
    "banking",
    "confirm",
    "authentication",
    "authorize",
    "unlock",
    "suspended",
    "urgent",
    "alert",
    "refund",
    "gift",
    "free",
    "bonus",
    "prize",
}

SHORTENER_DOMAINS = {
    "bit.ly",
    "tinyurl.com",
    "t.co",
    "goo.gl",
    "ow.ly",
    "is.gd",
    "buff.ly",
    "cutt.ly",
    "shorturl.at",
    "rebrand.ly",
    "tiny.cc",
}

SUSPICIOUS_TLDS = {
    "zip",
    "mov",
    "click",
    "top",
    "xyz",
    "tk",
    "ml",
    "ga",
    "cf",
    "gq",
    "work",
    "country",
    "download",
    "stream",
}

COMMON_BRANDS = {
    "paypal",
    "google",
    "microsoft",
    "apple",
    "amazon",
    "facebook",
    "instagram",
    "netflix",
    "whatsapp",
    "linkedin",
    "bank",
}


@dataclass
class URLAnalysis:
    normalized_url: str
    prediction: str
    risk_score: float
    confidence: float
    risk_level: str
    features: dict[str, Any]
    indicators: list[dict[str, Any]]


def _normalize_url(url: str) -> str:
    url = url.strip()

    if not url:
        raise ValueError("URL cannot be empty.")

    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        url = "https://" + url

    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
        parsed.port  # Validate that a supplied port is numeric and in range.
    except ValueError as exc:
        raise ValueError("Invalid URL host or port.") from exc

    if not parsed.netloc or not hostname or any(character.isspace() for character in parsed.netloc):
        raise ValueError("Invalid URL. A valid domain is required.")

    return url


def _is_ip_address(hostname: str) -> bool:
    if not hostname:
        return False

    try:
        ipaddress.ip_address(hostname)
        return True
    except ValueError:
        return False


def _entropy(value: str) -> float:
    if not value:
        return 0.0

    frequencies = {
        character: value.count(character)
        for character in set(value)
    }

    length = len(value)

    return -sum(
        (count / length) * math.log2(count / length)
        for count in frequencies.values()
    )


def _extract_features(url: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    parsed = urlparse(url)

    hostname = (parsed.hostname or "").lower()
    path = parsed.path or ""
    query = parsed.query or ""
    full_lower = url.lower()

    labels = hostname.split(".") if hostname else []
    query_parameters = parse_qs(query, keep_blank_values=True)

    keyword_matches = sorted(
        {
            keyword
            for keyword in SUSPICIOUS_KEYWORDS
            if keyword in full_lower
        }
    )

    brand_matches = sorted(
        {
            brand
            for brand in COMMON_BRANDS
            if brand in hostname
        }
    )

    suspicious_tld = False

    if hostname and "." in hostname:
        tld = hostname.rsplit(".", 1)[-1]
        suspicious_tld = tld in SUSPICIOUS_TLDS
    else:
        tld = ""

    is_shortener = hostname in SHORTENER_DOMAINS
    is_ip = _is_ip_address(hostname)

    hyphen_count = hostname.count("-")
    subdomain_count = max(0, len(labels) - 2)

    digit_count = sum(character.isdigit() for character in url)
    special_character_count = sum(
        character in "@%=&?_-."
        for character in url
    )

    features = {
        "scheme": parsed.scheme.lower(),
        "hostname": hostname,
        "port": parsed.port,
        "path": path,
        "query_parameter_count": len(query_parameters),
        "url_length": len(url),
        "hostname_length": len(hostname),
        "path_length": len(path),
        "subdomain_count": subdomain_count,
        "hyphen_count": hyphen_count,
        "digit_count": digit_count,
        "special_character_count": special_character_count,
        "has_https": parsed.scheme.lower() == "https",
        "has_at_symbol": "@" in url,
        "has_double_slash_path": "//" in path,
        "has_percent_encoding": "%" in url,
        "is_ip_address": is_ip,
        "is_shortened_url": is_shortener,
        "suspicious_tld": suspicious_tld,
        "tld": tld,
        "keyword_matches": keyword_matches,
        "brand_matches": brand_matches,
        "hostname_entropy": round(_entropy(hostname), 4),
    }

    indicators: list[dict[str, Any]] = []

    def add_indicator(
        name: str,
        severity: str,
        description: str,
        points: int,
    ) -> None:
        indicators.append(
            {
                "name": name,
                "severity": severity,
                "description": description,
                "points": points,
            }
        )

    if not features["has_https"]:
        add_indicator(
            "No HTTPS",
            "MEDIUM",
            "The URL does not use HTTPS.",
            12,
        )

    if is_ip:
        add_indicator(
            "IP Address Host",
            "HIGH",
            "The URL uses an IP address instead of a conventional domain name.",
            25,
        )

    if is_shortener:
        add_indicator(
            "URL Shortener",
            "MEDIUM",
            "The domain belongs to a known URL-shortening service.",
            10,
        )

    if suspicious_tld:
        add_indicator(
            "Suspicious TLD",
            "MEDIUM",
            f"The top-level domain '.{tld}' is frequently associated with suspicious or disposable domains.",
            10,
        )

    if len(url) > 120:
        add_indicator(
            "Very Long URL",
            "MEDIUM",
            "The URL is unusually long.",
            10,
        )
    elif len(url) > 80:
        add_indicator(
            "Long URL",
            "LOW",
            "The URL is longer than typical navigation URLs.",
            5,
        )

    if subdomain_count >= 3:
        add_indicator(
            "Excessive Subdomains",
            "MEDIUM",
            "The domain contains multiple nested subdomains.",
            10,
        )

    if hyphen_count >= 3:
        add_indicator(
            "Multiple Hyphens",
            "LOW",
            "The hostname contains several hyphens.",
            5,
        )

    if "@" in url:
        add_indicator(
            "At-Symbol Obfuscation",
            "HIGH",
            "The URL contains an '@' symbol that can obscure the actual destination.",
            25,
        )

    if "//" in path:
        add_indicator(
            "Double Slash Path",
            "MEDIUM",
            "The path contains a double slash that may indicate URL obfuscation.",
            8,
        )

    if "%" in url:
        add_indicator(
            "Percent Encoding",
            "LOW",
            "The URL contains percent-encoded characters.",
            4,
        )

    if keyword_matches:
        points = min(20, 4 * len(keyword_matches))

        add_indicator(
            "Suspicious Keywords",
            "HIGH" if len(keyword_matches) >= 3 else "MEDIUM",
            "Security, verification, payment, account, or urgency-related keywords were detected.",
            points,
        )

    if brand_matches:
        add_indicator(
            "Brand Reference",
            "MEDIUM",
            "A well-known brand name appears in the hostname and should be verified against the legitimate domain.",
            8,
        )
    hostname_entropy = features["hostname_entropy"]

    if hostname_entropy >= 4.0:
        add_indicator(
            "High Domain Entropy",
            "MEDIUM",
            "The hostname has relatively high character randomness.",
            8,
        )

    if digit_count >= 8:
        add_indicator(
            "Many Numeric Characters",
            "LOW",
            "The URL contains an unusually high number of digits.",
            5,
        )

    return features, indicators


def analyze_url(url: str) -> dict[str, Any]:
    normalized_url = _normalize_url(url)

    features, indicators = _extract_features(normalized_url)

    raw_score = sum(
        indicator["points"]
        for indicator in indicators
    )

    risk_score = min(100.0, float(raw_score))

    if risk_score >= 60:
        prediction = "HIGH_RISK_INDICATORS_DETECTED"
        risk_level = "HIGH"
    elif risk_score >= 30:
        prediction = "SUSPICIOUS_INDICATORS_DETECTED"
        risk_level = "MEDIUM"
    else:
        prediction = "NO_HIGH_RISK_INDICATORS_REPORTED"
        risk_level = "LOW"

    return {
        "status": "URL_ANALYSIS_COMPLETED",
        "url": normalized_url,
        "ai_classification": {
            "prediction": prediction,
            "risk_score": round(risk_score, 2),
            "risk_level": risk_level,
            "confidence": None,
            "confidence_status": "NOT_VALIDATED",
            "model": "Explainable URL Risk Engine",
            "model_type": "Rule-based prototype",
            "calibrated": False,
            "note": (
                "Prototype URL risk score based on structural and " 
                "lexical indicators. The rule score is not calibrated, and the result does not establish fraud or maliciousness."
            ),
        },
        "url_features": features,
        "suspicious_indicators": indicators,
        "evidence": [
            "URL successfully received.",
            "URL structure analyzed.",
            "Domain characteristics extracted.",
            "Security indicators evaluated.",
            "Suspicious lexical indicators evaluated.",
            "Explainable risk assessment completed.",
        ],
    }
