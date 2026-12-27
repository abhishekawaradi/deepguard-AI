from typing import Any


def _safe_float(value: Any):
    """
    Convert a value to float when possible.
    """
    try:
        if value is None:
            return None

        return float(value)

    except (TypeError, ValueError):
        return None


def build_evidence_fusion(
    deepfake_results: dict,
    forensic_results: dict,
    face_results: dict,
    geometry_results: dict,
    symmetry_results: dict,
    displacement_results: dict,
    texture_results: dict,
    artifact_results: dict
) -> dict:
    """
    Build a transparent evidence summary.

    IMPORTANT:
    This is NOT a calibrated probability model.

    The purpose is to organize independent forensic
    observations without pretending that heuristic
    measurements represent forensic certainty.
    """

    evidence_items = []

    # ==================================================
    # 1. AI classifier evidence
    # ==================================================

    prediction = deepfake_results.get(
        "prediction"
    )

    fake_probability = _safe_float(
        deepfake_results.get(
            "fake_probability"
        )
    )

    real_probability = _safe_float(
        deepfake_results.get(
            "real_probability"
        )
    )

    if prediction is not None:

        evidence_items.append({
            "category": "AI_CLASSIFICATION",
            "signal": "ResNet-18 deepfake classification",
            "observation": prediction,
            "fake_probability": fake_probability,
            "real_probability": real_probability,
            "interpretation": (
                "Model-based classification output. "
                "This is not calibrated forensic certainty."
            )
        })

    # ==================================================
    # 2. Image forensic evidence
    # ==================================================

    if forensic_results:

        evidence_items.append({
            "category": "IMAGE_FORENSICS",
            "signal": "Digital image forensic analysis",
            "observation": "COMPLETED",
            "details": {
                "metadata": forensic_results.get(
                    "metadata"
                ),
                "statistics": forensic_results.get(
                    "statistics"
                ),
                "ela": forensic_results.get(
                    "ela"
                ),
                "compression": forensic_results.get(
                    "compression"
                )
            },
            "interpretation": (
                "Image-level forensic measurements "
                "are reported as observations and "
                "are not individually treated as proof "
                "of manipulation."
            )
        })

    # ==================================================
    # 3. Face detection
    # ==================================================

    face_count = face_results.get(
        "face_count"
    )

    if face_count is not None:

        evidence_items.append({
            "category": "FACE_FORENSICS",
            "signal": "Face detection",
            "observation": (
                f"{face_count} face(s) detected"
            ),
            "interpretation": (
                "Face detection provides structural "
                "context for downstream facial analysis."
            )
        })

    # ==================================================
    # 4. Facial geometry
    # ==================================================

    if geometry_results:

        evidence_items.append({
            "category": "FACIAL_GEOMETRY",
            "signal": "Facial geometry analysis",
            "observation": "COMPLETED",
            "details": geometry_results,
            "interpretation": (
                "Geometric measurements describe "
                "facial structure and should be "
                "interpreted together with other evidence."
            )
        })

    # ==================================================
    # 5. Facial symmetry
    # ==================================================

    if symmetry_results:

        evidence_items.append({
            "category": "FACIAL_SYMMETRY",
            "signal": "Facial symmetry analysis",
            "observation": "COMPLETED",
            "details": symmetry_results,
            "interpretation": (
                "Symmetry measurements are heuristic "
                "indicators and are not direct proof "
                "of synthetic generation."
            )
        })

    # ==================================================
    # 6. Landmark displacement
    # ==================================================

    if displacement_results:

        evidence_items.append({
            "category": "LANDMARK_DISPLACEMENT",
            "signal": "Facial landmark displacement",
            "observation": "COMPLETED",
            "details": displacement_results,
            "interpretation": (
                "Landmark displacement provides "
                "additional facial consistency measurements."
            )
        })

    # ==================================================
    # 7. Facial texture
    # ==================================================

    if texture_results:

        evidence_items.append({
            "category": "FACIAL_TEXTURE",
            "signal": "Facial texture analysis",
            "observation": "COMPLETED",
            "details": texture_results,
            "interpretation": (
                "Texture measurements examine local "
                "image characteristics around detected faces."
            )
        })

    # ==================================================
    # 8. Facial artifacts
    # ==================================================

    if artifact_results:

        evidence_items.append({
            "category": "FACIAL_ARTIFACTS",
            "signal": "Facial artifact analysis",
            "observation": "COMPLETED",
            "details": artifact_results,
            "interpretation": (
                "Eye, mouth, hair, ear and related "
                "artifact measurements are heuristic "
                "forensic observations."
            )
        })

    # ==================================================
    # 9. Evidence status
    # ==================================================

    completed_modules = len(
        evidence_items
    )

    if completed_modules == 0:

        evidence_status = "NO_EVIDENCE"

    elif prediction is not None:

        evidence_status = "MULTIMODAL_EVIDENCE_AVAILABLE"

    else:

        evidence_status = "FORENSIC_EVIDENCE_ONLY"

    # ==================================================
    # 10. Model interpretation
    # ==================================================

    if prediction == "fake":

        ai_interpretation = (
            "The trained prototype classifier "
            "selected the fake class for this image."
        )

    elif prediction == "real":

        ai_interpretation = (
            "The trained prototype classifier "
            "selected the real class for this image."
        )

    else:

        ai_interpretation = (
            "The trained classifier did not "
            "produce a usable prediction."
        )

    # ==================================================
    # 11. Final evidence report
    # ==================================================

    return {

        "status": evidence_status,

        "fusion_method": (
            "Transparent multimodal evidence aggregation"
        ),

        "calibrated_probability": None,

        "calibrated": False,

        "calibration_status": "NOT_CONFIGURED",

        "calibration_reason": (
            "No calibrated joint multimodal probability model is configured."
        ),

        "overall_risk_score": None,

        "overall_risk_level": (
            "NOT_CALIBRATED"
        ),

        "ai_interpretation": ai_interpretation,

        "module_count": completed_modules,

        "evidence_items": evidence_items,

        "limitations": [

            "The current system does not contain "
            "a calibrated multimodal probability model.",

            "The ResNet-18 probability is specific "
            "to the trained prototype model.",

            "Heuristic forensic measurements are "
            "observations rather than independent "
            "proof of manipulation.",

            "Results may vary with image quality, "
            "compression, resolution and dataset "
            "characteristics.",

            "Human or expert review may be required "
            "for high-stakes forensic conclusions."

        ]

    }
