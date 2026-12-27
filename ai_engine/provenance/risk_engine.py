def assess_provenance_risk(metadata: dict) -> dict:
    indicators = []
    score = 0

    extension = str(metadata.get("extension") or "").lower()
    exif_present = bool(metadata.get("exif_present"))
    exif = metadata.get("exif") or {}

    if not exif_present:
        indicators.append({
            "name": "Missing EXIF metadata",
            "severity": "LOW",
            "points": 5,
            "description": (
                "The image does not contain readable EXIF metadata. "
                "Metadata absence alone does not prove manipulation."
            ),
        })
        score += 5

    software = str(exif.get("Software") or "").strip()

    if software:
        indicators.append({
            "name": "Editing software metadata",
            "severity": "MEDIUM",
            "points": 15,
            "description": (
                f"Metadata identifies software as '{software}'. "
                "This may indicate post-capture processing."
            ),
        })
        score += 15

    if extension in {".jpg", ".jpeg"} and metadata.get("format") == "PNG":
        indicators.append({
            "name": "Format inconsistency",
            "severity": "MEDIUM",
            "points": 20,
            "description": (
                "The file extension and detected image format do not match."
            ),
        })
        score += 20

    score = min(float(score), 100.0)

    if score >= 70:
        risk_level = "HIGH"
    elif score >= 45:
        risk_level = "MODERATE"
    else:
        risk_level = "LOW"

    return {
        "risk_score": score,
        "risk_level": risk_level,
        "indicators": indicators,
        "note": (
            "Provenance indicators are forensic signals and should not "
            "be treated as conclusive proof of manipulation."
        ),
    }
