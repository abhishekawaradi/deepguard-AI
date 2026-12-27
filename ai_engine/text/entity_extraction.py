import re

URL_PATTERN = re.compile(
    r"(?i)\b(?:https?://|www\.)[^\s<>()]+"
)

OCR_URL_PATTERN = re.compile(
    r"(?i)\b(?:https?|www)[/:][^\s<>()]+"
)

EMAIL_PATTERN = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)

PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+?\d[\d\s().-]{8,}\d)(?!\d)"
)

OTP_PATTERN = re.compile(
    r"(?i)\b(?:otp|one[-\s]?time\s+password|verification\s+code|security\s+code)\b"
)

CREDENTIAL_PATTERN = re.compile(
    r"(?i)\b(?:password|passwd|passcode|pin|username|login|"
    r"user\s*id|credential|credentials)\b"
)

PAYMENT_PATTERN = re.compile(
    r"(?i)\b(?:upi|payment|pay|transfer|refund|money|bank\s+account|"
    r"credit\s+card|debit\s+card|card\s+number|cvv|account\s+number|"
    r"transaction)\b"
)

URGENCY_PATTERN = re.compile(
    r"(?i)\b(?:urgent|immediately|now|today|asap|"
    r"act\s+now|last\s+warning|final\s+warning)\b"
)


def _unique(values: list[str]) -> list[str]:
    seen = set()
    result = []

    for value in values:
        normalized = value.strip()

        if not normalized:
            continue

        key = normalized.lower()

        if key in seen:
            continue

        seen.add(key)
        result.append(normalized)

    return result


def _normalize_ocr_url(value: str) -> str:
    """
    Recover common OCR corruption in URL prefixes.

    Examples:
        https/example.com
        https/example.com
        https/example.com
        http/example.com

    The original OCR text is preserved separately.
    """
    value = value.strip().rstrip(".,;:!?)]}")

    lowered = value.lower()

    if lowered.startswith("https/"):
        return "https://" + value[6:]

    if lowered.startswith("http/"):
        return "http://" + value[5:]

    if lowered.startswith("https:"):
        return "https://" + value[6:].lstrip("/")

    if lowered.startswith("http:"):
        return "http://" + value[5:].lstrip("/")

    if lowered.startswith("www/"):
        return "https://www." + value[4:]

    if lowered.startswith("www:"):
        return "https://www." + value[4:].lstrip("/")

    return value


def _extract_urls(text: str) -> dict:
    normal_urls = URL_PATTERN.findall(text)
    ocr_candidates = OCR_URL_PATTERN.findall(text)

    recovered_urls = []

    for candidate in ocr_candidates:
        normalized = _normalize_ocr_url(candidate)

        if normalized != candidate:
            recovered_urls.append(normalized)

    return {
        "urls": _unique(normal_urls),
        "ocr_recovered_urls": _unique(recovered_urls),
    }


def extract_entities(text: str) -> dict:
    """
    Extract potentially relevant entities from OCR or plain text.

    This function performs extraction only. It does not decide
    whether the content is malicious or fraudulent.

    OCR-recovered URLs are reported separately from normal URLs
    so that forensic normalization remains transparent.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")

    url_result = _extract_urls(text)

    emails = EMAIL_PATTERN.findall(text)
    phones = PHONE_PATTERN.findall(text)
    otp_terms = OTP_PATTERN.findall(text)
    credential_terms = CREDENTIAL_PATTERN.findall(text)
    payment_terms = PAYMENT_PATTERN.findall(text)
    urgency_terms = URGENCY_PATTERN.findall(text)

    return {
        "urls": _unique(url_result["urls"]),
        "ocr_recovered_urls": _unique(
            url_result["ocr_recovered_urls"]
        ),
        "emails": _unique(emails),
        "phone_numbers": _unique(phones),
        "otp_indicators": _unique(otp_terms),
        "credential_indicators": _unique(credential_terms),
        "payment_indicators": _unique(payment_terms),
        "urgency_indicators": _unique(urgency_terms),
        "entity_counts": {
            "urls": len(_unique(url_result["urls"])),
            "ocr_recovered_urls": len(
                _unique(url_result["ocr_recovered_urls"])
            ),
            "emails": len(_unique(emails)),
            "phone_numbers": len(_unique(phones)),
            "otp_indicators": len(_unique(otp_terms)),
            "credential_indicators": len(
                _unique(credential_terms)
            ),
            "payment_indicators": len(_unique(payment_terms)),
            "urgency_indicators": len(
                _unique(urgency_terms)
            ),
        },
    }