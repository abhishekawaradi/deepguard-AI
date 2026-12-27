def assess_text_risk(entities: dict, text: str = "") -> dict:
    """
    Assess scam/phishing risk from extracted text entities.

    This is an explainable heuristic layer.
    It does not establish malicious intent or fraud as a fact.
    """

    indicators = []
    score = 0.0

    urls = entities.get("urls", [])
    recovered_urls = entities.get("ocr_recovered_urls", [])
    emails = entities.get("emails", [])
    phones = entities.get("phone_numbers", [])
    otp_indicators = entities.get("otp_indicators", [])
    credential_indicators = entities.get(
        "credential_indicators", []
    )
    payment_indicators = entities.get(
        "payment_indicators", []
    )
    urgency_indicators = entities.get(
        "urgency_indicators", []
    )

    if urls:
        points = min(20.0, len(urls) * 10.0)
        score += points

        indicators.append({
            "name": "URL present",
            "severity": "MEDIUM",
            "points": points,
            "description": (
                f"{len(urls)} URL(s) were extracted from the text."
            ),
        })

    if recovered_urls:
        points = min(15.0, len(recovered_urls) * 10.0)
        score += points

        indicators.append({
            "name": "OCR-recovered URL",
            "severity": "MEDIUM",
            "points": points,
            "description": (
                f"{len(recovered_urls)} URL(s) were recovered "
                "from OCR-corrupted text."
            ),
        })

    if emails:
        points = min(10.0, len(emails) * 5.0)
        score += points

        indicators.append({
            "name": "Email address present",
            "severity": "LOW",
            "points": points,
            "description": (
                f"{len(emails)} email address(es) were extracted."
            ),
        })

    if phones:
        points = min(10.0, len(phones) * 5.0)
        score += points

        indicators.append({
            "name": "Phone number present",
            "severity": "LOW",
            "points": points,
            "description": (
                f"{len(phones)} phone number(s) were extracted."
            ),
        })

    if otp_indicators:
        points = 25.0
        score += points

        indicators.append({
            "name": "OTP request indicator",
            "severity": "HIGH",
            "points": points,
            "description": (
                "The text contains terminology associated "
                "with one-time passwords or verification codes."
            ),
        })

    if credential_indicators:
        points = 25.0
        score += points

        indicators.append({
            "name": "Credential request indicator",
            "severity": "HIGH",
            "points": points,
            "description": (
                "The text contains terminology associated "
                "with passwords or account credentials."
            ),
        })

    if payment_indicators:
        points = 20.0
        score += points

        indicators.append({
            "name": "Payment/banking indicator",
            "severity": "HIGH",
            "points": points,
            "description": (
                "The text contains payment, banking, card, "
                "transaction, or financial terminology."
            ),
        })

    if urgency_indicators:
        points = min(20.0, len(urgency_indicators) * 5.0)
        score += points

        indicators.append({
            "name": "Urgency/social-engineering indicator",
            "severity": "MEDIUM",
            "points": points,
            "description": (
                f"{len(urgency_indicators)} urgency-related "
                "term(s) were detected."
            ),
        })

    score = min(score, 100.0)

    if score >= 70:
        risk_level = "HIGH"
        prediction = "HIGH_RISK_TEXT_INDICATORS_DETECTED"
    elif score >= 45:
        risk_level = "MODERATE"
        prediction = "SUSPICIOUS_TEXT_INDICATORS_DETECTED"
    else:
        risk_level = "LOW"
        prediction = "NO_HIGH_RISK_TEXT_INDICATORS_REPORTED"

    return {
        "prediction": prediction,
        "risk_score": round(score, 2),
        "risk_level": risk_level,
        "indicators": indicators,
        "indicator_count": len(indicators),
        "note": (
            "This assessment is an explainable heuristic based "
            "on extracted textual indicators. It is not conclusive "
            "proof of fraud or malicious intent."
        ),
    }
