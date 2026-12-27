"""Offline QR-code extraction and quishing (QR phishing) classification."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import cv2
import numpy as np


URL_RE = re.compile(r"(?i)\bhttps?://[^\s<>'\"]+")
UPI_RE = re.compile(r"(?i)^upi://pay\b")
CRYPTO_RE = re.compile(r"(?i)^(?:bitcoin:|ethereum:|0x[a-f0-9]{40}\b|[13][a-km-zA-HJ-NP-Z1-9]{25,34}\b)")
WIFI_RE = re.compile(r"(?i)^WIFI:")


def _classify_payload(payload: str) -> dict[str, Any]:
    text = payload.strip()
    lowered = text.lower()
    urls = URL_RE.findall(text)

    if UPI_RE.match(text):
        parsed = urlparse(text)
        params = parse_qs(parsed.query)
        payee = (params.get("pa") or [""])[0]
        payee_name = (params.get("pn") or [""])[0]
        amount = (params.get("am") or [""])[0]
        mode = (params.get("mode") or [""])[0]
        return {
            "payload": text,
            "payload_type": "UPI_PAYMENT_INTENT",
            "urls": urls,
            "payment_details": {
                "payee_vpa": payee or None,
                "payee_name": payee_name or None,
                "amount": amount or None,
                "mode": mode or None,
            },
            "indicators": [
                "QR code encodes a UPI payment intent; verify payee identity before approving any collect or transfer request."
            ],
            "risk_hint": "HIGH" if amount or mode else "MODERATE",
        }

    if lowered.startswith(("http://", "https://")) or urls:
        primary = urls[0] if urls else text
        parsed = urlparse(primary if "://" in primary else f"https://{primary}")
        host = (parsed.hostname or "").lower()
        indicators = ["QR code redirects to an external web URL."]
        risk_hint = "MODERATE"
        if primary.lower().startswith("http://"):
            indicators.append("QR destination uses unencrypted HTTP.")
            risk_hint = "HIGH"
        if host in {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "cutt.ly", "rebrand.ly", "is.gd", "shorturl.at"}:
            indicators.append(f"QR destination hides behind URL shortener ({host}).")
            risk_hint = "HIGH"
        return {
            "payload": text,
            "payload_type": "URL",
            "urls": urls or [primary],
            "destination_host": host or None,
            "indicators": indicators,
            "risk_hint": risk_hint,
        }

    if CRYPTO_RE.match(text):
        return {
            "payload": text,
            "payload_type": "CRYPTO_PAYMENT",
            "urls": [],
            "indicators": ["QR code contains a cryptocurrency wallet or payment URI."],
            "risk_hint": "MODERATE",
        }

    if WIFI_RE.match(text):
        return {
            "payload": text,
            "payload_type": "WIFI_CREDENTIALS",
            "urls": [],
            "indicators": ["QR code encodes Wi-Fi network provisioning credentials."],
            "risk_hint": "LOW",
        }

    return {
        "payload": text,
        "payload_type": "TEXT",
        "urls": urls,
        "indicators": ["QR code contains plain text payload."],
        "risk_hint": "LOW",
    }


def _decode_variants(image: np.ndarray) -> list[str]:
    detector = cv2.QRCodeDetector()
    found: list[str] = []

    def _collect(mat: np.ndarray) -> None:
        try:
            ok, decoded_info, _, _ = detector.detectAndDecodeMulti(mat)
            if ok and decoded_info:
                for item in decoded_info:
                    text = str(item or "").strip()
                    if text and text not in found:
                        found.append(text)
        except cv2.error:
            pass
        if not found:
            try:
                single, _, _ = detector.detectAndDecode(mat)
                text = str(single or "").strip()
                if text and text not in found:
                    found.append(text)
            except cv2.error:
                pass

    _collect(image)
    if found:
        return found

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image
    _collect(gray)
    if found:
        return found

    # Upscale small screenshots or low-resolution QR crops, then apply Otsu binarization.
    height, width = gray.shape[:2]
    if max(height, width) < 1200:
        upscaled = cv2.resize(gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        _collect(upscaled)
        if not found:
            _, binary = cv2.threshold(upscaled, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            _collect(binary)
    else:
        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        _collect(binary)

    return found


def scan_qr_codes(image_path: str | Path) -> dict[str, Any]:
    """Scan an image file for QR codes and classify potential quishing indicators."""
    path = Path(image_path)
    if not path.is_file():
        return {"status": "FILE_NOT_FOUND", "qr_count": 0, "qr_codes": [], "extracted_urls": []}

    image = cv2.imread(str(path))
    if image is None:
        return {"status": "UNDECODABLE_IMAGE", "qr_count": 0, "qr_codes": [], "extracted_urls": []}

    payloads = _decode_variants(image)
    records = [_classify_payload(payload) for payload in payloads]
    extracted_urls: list[str] = []
    for record in records:
        for url in record.get("urls", []):
            if url not in extracted_urls:
                extracted_urls.append(url)

    return {
        "status": "QR_SCAN_COMPLETED",
        "qr_count": len(records),
        "qr_codes": records,
        "extracted_urls": extracted_urls,
        "has_payment_qr": any(item["payload_type"] in {"UPI_PAYMENT_INTENT", "CRYPTO_PAYMENT"} for item in records),
        "has_url_qr": any(item["payload_type"] == "URL" for item in records),
    }
