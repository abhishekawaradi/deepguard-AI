"""Authenticated inspection of modality-specific calibration readiness."""

import hashlib
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends

from ai_engine.models.deepfake_classifier import _get_classifier
from ai_engine.audio.classifier import MODEL_PATH as AUDIO_MODEL_PATH
from backend.app.dependencies import get_current_user
from backend.app.database.models import User


router = APIRouter(prefix="/api/calibration", tags=["Calibration"])


def _status(
    status: str,
    reason: str,
    next_action: str,
    *,
    method: str | None = None,
    **metadata: Any,
) -> dict[str, Any]:
    return {
        "status": status,
        "method": method,
        "artifact_compatible": False,
        "evaluation_complete": False,
        "fit_metrics": None,
        "metrics": None,
        "reason": reason,
        "next_action": next_action,
        **metadata,
    }


def _not_applicable(reason: str, next_action: str, *, method: str = "heuristic_rules") -> dict[str, Any]:
    return _status(
        "NOT_APPLICABLE",
        reason,
        next_action,
        method=method,
        probability_applicable=False,
        calibrated_probability_available=False,
    )


def _file_sha256(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


@router.get("/status")
def get_calibration_status(current_user: User = Depends(get_current_user)):
    """Report calibration state without disclosing server paths or credentials."""
    classifier = _get_classifier()
    if classifier.model_status == "READY":
        image = classifier.calibration_status()
        image["model_available"] = True
        image["model_name"] = classifier.model_name
        image["class_mapping"] = {name: index for index, name in enumerate(classifier.class_names)}
    else:
        image = {
            **_status(
                "NOT_CONFIGURED",
                "The active image checkpoint is unavailable, so compatibility cannot be established.",
                "Restore a valid model checkpoint, restart the service, then inspect calibration status again.",
                method="temperature_scaling",
            ),
            "model_available": False,
            "model_identifier": classifier.model_identifier,
            "model_version": classifier.model_version,
            "checkpoint_sha256": classifier.checkpoint_sha256,
            "preprocessing_version": classifier.preprocessing_version,
        }

    audio_hash = _file_sha256(AUDIO_MODEL_PATH) if AUDIO_MODEL_PATH.is_file() else None
    audio_status = _status(
        "INSUFFICIENT_DATA",
        "The active audio model is a RandomForestClassifier using 90 MFCC/spectral features. It returns predict_proba scores, but there is no signed audio calibrator or speaker-disjoint independent evaluation. The saved project evaluation has only 20 samples and is not speaker-disjoint.",
        "Collect rights-reviewed speaker- and source-disjoint training, calibration, and independent evaluation manifests for this exact audio model and feature pipeline; fit and validate a separate audio calibrator.",
        method=None,
        probability_applicable=True,
        calibrated_probability_available=False,
        model_available=audio_hash is not None,
        model_identifier="DeepGuard audio RandomForest prototype",
        model_version=(f"sha256:{audio_hash[:16]}" if audio_hash else "NOT_REPORTED"),
        checkpoint_sha256=audio_hash,
        class_mapping={"real": 0, "fake": 1},
        preprocessing_version="librosa-mono-16000hz-mfcc20-delta1+spectral5-mean-std-90d-v1",
        evaluation_sample_count=20,
    )

    modalities = {
        "IMAGE": image,
        "VIDEO": _status(
            "INSUFFICIENT_DATA",
            "Video analysis samples up to 20 frames and reports their arithmetic mean as a video score. Correlated frames are not independent video cases, and no separately fitted video-level calibration artifact or labeled source-disjoint video evaluation exists.",
            "Collect rights-reviewed video-level labels and split by source video/subject into training, calibration, and independent evaluation sets; calibrate the final video aggregate, not individual frames.",
            method=None,
            probability_applicable=True,
            calibrated_probability_available=False,
            model_available=classifier.model_status == "READY",
            model_identifier=classifier.model_identifier,
            model_version=classifier.model_version,
            checkpoint_sha256=classifier.checkpoint_sha256,
            preprocessing_version=classifier.preprocessing_version,
            aggregation_method="arithmetic_mean_of_up_to_20_sampled_frame_fake_class_raw_softmax_scores",
            calibration_unit="video",
        ),
        "AUDIO": audio_status,
        "URL": _not_applicable(
            "URL analysis uses lexical/domain rule indicators and weighted heuristic risk scoring; it is not a probabilistic classifier.",
            "Keep the result labeled as a heuristic risk indicator and retain the triggered indicators; no calibration artifact applies to the current rule engine.",
        ),
        "APK": _not_applicable(
            "APK analysis is static parsing and weighted rule indicators; it does not produce a probabilistic classifier output.",
            "Keep the result labeled as a heuristic risk indicator and retain the static findings; no calibration artifact applies to the current rule engine.",
        ),
        "TEXT": _not_applicable(
            "OCR is an extraction step; the current text/scam assessment uses keyword and indicator rules, not a probabilistic text classifier. OCR confidence is not fraud probability.",
            "Keep OCR extraction confidence separate from explainable heuristic scam indicators. A future probabilistic classifier would need its own labeled, independent calibration pipeline.",
        ),
        "PROVENANCE": _not_applicable(
            "Provenance analysis reports file metadata, hashes, timestamps, and rule-based observations; it is not a probability model.",
            "Report provenance observations directly and preserve their source metadata; do not convert missing or inconsistent metadata into a probability.",
        ),
        "CASE_FUSION": _status(
            "INSUFFICIENT_DATA",
            "Case fusion performs exact-text categorical correlation of reported indicators. It does not combine modality scores or calculate a joint case probability, and no labeled case-level fusion model or evaluation dataset exists.",
            "Keep the evidence summary and modality findings. A probability requires a defined case-level target, source-disjoint training/calibration/evaluation cases, missingness policy, a versioned fusion model, and independent calibration/evaluation.",
            method="categorical_indicator_correlation",
            probability_applicable=False,
            calibrated_probability_available=False,
            model_available=False,
            model_identifier=None,
            model_version=None,
            combined_suspicion_score=None,
        ),
    }
    return {
        "status": "available",
        "calibration_method_supported": "temperature_scaling",
        "modalities": modalities,
        "disclaimer": "Calibration describes probability reliability on a defined data domain; it does not establish model accuracy or forensic validity.",
    }
