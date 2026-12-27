import json
from typing import Any, Dict, Optional
import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ai_engine.fusion import fuse_results
from ai_engine.url.detector import analyze_url
from backend.app.database.database import get_db
from backend.app.database.models import Analysis, Case, Evidence, User
from backend.app.dependencies import get_current_user
from backend.app.services.case_access import get_accessible_case
from backend.app.services.evidence_service import append_custody_event


router = APIRouter(
    prefix="/api/fusion",
    tags=["Cross-Modal Fusion"],
)

logger = logging.getLogger(__name__)


SUPPORTED_MODALITIES = {
    "IMAGE",
    "VIDEO",
    "AUDIO",
    "URL",
    "APK",
    "TEXT",
    "PROVENANCE",
}


class FusionRequest(BaseModel):
    image: Optional[Dict[str, Any]] = None
    video: Optional[Dict[str, Any]] = None
    audio: Optional[Dict[str, Any]] = None
    url: Optional[Dict[str, Any]] = None
    apk: Optional[Dict[str, Any]] = None
    text: Optional[Dict[str, Any]] = None
    provenance: Optional[Dict[str, Any]] = None


def _analysis_to_result(analysis: Analysis, forensic_result: dict | None = None) -> dict:
    """
    Convert a persisted Analysis row into the dictionary format
    expected by the Fusion Engine.
    """

    result = {}

    if analysis.result_json:
        try:
            parsed = json.loads(analysis.result_json)

            if isinstance(parsed, dict):
                result = parsed

        except (json.JSONDecodeError, TypeError):
            result = {}

    # Preserve database-level values even when result_json is incomplete.
    result.setdefault("analysis_id", analysis.id)
    result.setdefault("analysis_type", analysis.analysis_type)
    result.setdefault("filename", analysis.filename)
    result.setdefault("sha256", analysis.sha256)
    result.setdefault("prediction", analysis.prediction)
    result.setdefault("risk_score", analysis.risk_score)
    result.setdefault("risk_level", analysis.risk_level)
    result.setdefault("status", "ANALYSIS_COMPLETED")
    if forensic_result:
        result["forensic_result"] = forensic_result

    return result


def _load_case_modalities(
    analyses: list[Analysis],
    normalized_by_analysis: dict[str, dict] | None = None,
) -> dict:
    """
    Select the newest available analysis for each supported modality.

    Existing FUSION analyses are deliberately ignored so that
    repeated case fusion does not recursively fuse previous fusion results.
    """

    modality_results = {}

    for analysis in analyses:
        analysis_type = (analysis.analysis_type or "").strip().upper()

        if analysis_type not in SUPPORTED_MODALITIES:
            continue

        if analysis_type == "FUSION":
            continue

        if analysis_type not in modality_results:
            modality_results[analysis_type] = _analysis_to_result(
                analysis,
                (normalized_by_analysis or {}).get(analysis.id),
            )

    return modality_results


def _get_modality(
    results: dict,
    modality: str,
) -> Optional[dict]:
    return results.get(modality)


@router.post("/analyze")
def analyze_fusion(request: FusionRequest):
    """
    Combine explicitly supplied DeepGuard AI forensic modalities.

    Supported modalities:
        IMAGE
        VIDEO
        AUDIO
        URL
        APK
        TEXT
        PROVENANCE

    Missing modalities are ignored rather than treated as zero-risk evidence.

    If a raw URL is supplied, the existing URL detector is executed
    automatically.
    """

    if not any(
        [
            request.image,
            request.video,
            request.audio,
            request.url,
            request.apk,
            request.text,
            request.provenance,
        ]
    ):
        raise HTTPException(
            status_code=400,
            detail="At least one modality result is required.",
        )

    try:
        url_result = request.url

        if isinstance(request.url, dict):
            raw_url = request.url.get("url")

            if isinstance(raw_url, str) and raw_url.strip():
                url_result = analyze_url(
                    raw_url.strip()
                )

        result = fuse_results(
            image=request.image,
            video=request.video,
            audio=request.audio,
            url=url_result,
            apk=request.apk,
            text=request.text,
            provenance=request.provenance,
        )

        return result

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="The fusion request contains invalid or unsupported modality data.",
        )

    except Exception as exc:
        logger.exception("Cross-modal fusion failed")
        raise HTTPException(
            status_code=500,
            detail="Cross-modal fusion could not be completed. Please retry or contact the system administrator.",
        )


@router.post("/case/{case_id}")
def analyze_case_fusion(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Run Fusion Engine v2 over the latest available analyses
    belonging to one investigation case.

    The resulting FUSION analysis is persisted in the same
    Analysis table used by the other DeepGuard modules.
    """

    case = get_accessible_case(db, case_id=case_id, user=current_user, write=True)

    if case is None:
        raise HTTPException(
            status_code=404,
            detail="Case not found.",
        )

    analyses = (
        db.query(Analysis)
        .filter(
            Analysis.case_id == case.id,
        )
        .order_by(Analysis.created_at.desc())
        .all()
    )

    evidence_rows = (
        db.query(Evidence)
        .filter(Evidence.analysis_id.is_not(None))
        .all()
    )
    normalized_by_analysis = {}
    for evidence in evidence_rows:
        if evidence.case_id != case.id or not evidence.analysis_id or not evidence.normalized_result_json:
            continue
        try:
            parsed = json.loads(evidence.normalized_result_json)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            normalized_by_analysis[evidence.analysis_id] = parsed
    modality_results = _load_case_modalities(analyses, normalized_by_analysis)

    if not modality_results:
        raise HTTPException(
            status_code=400,
            detail="No supported forensic analyses are available for this case.",
        )

    result = fuse_results(
        image=_get_modality(modality_results, "IMAGE"),
        video=_get_modality(modality_results, "VIDEO"),
        audio=_get_modality(modality_results, "AUDIO"),
        url=_get_modality(modality_results, "URL"),
        apk=_get_modality(modality_results, "APK"),
        text=_get_modality(modality_results, "TEXT"),
        provenance=_get_modality(modality_results, "PROVENANCE"),
    )

    combined_score = result.get("combined_suspicion_score")

    overall_assessment = result.get(
        "overall_assessment",
        "UNKNOWN",
    )

    risk_level = "NOT_ASSESSED" if combined_score is None else "NOT_CALIBRATED"

    fusion_analysis = Analysis(
        case_id=case.id,
        analysis_type="FUSION",
        filename=f"case_{case.case_number}_fusion",
        sha256=None,
        prediction=str(overall_assessment),
        risk_score=combined_score,
        risk_level=risk_level,
        result_json=json.dumps(result),
    )

    db.add(fusion_analysis)
    db.commit()
    db.refresh(fusion_analysis)
    append_custody_event(
        db,
        action="CASE_FUSION_ANALYSIS_COMPLETED",
        actor=current_user,
        case=case,
        details={
            "analysis_id": fusion_analysis.id,
            "modalities_used": result.get("modalities_used", []),
            "combined_score_calculated": False,
        },
    )

    return {
        "status": "success",
        "message": "Case-level multimodal fusion completed.",
        "case_id": case.id,
        "case_number": case.case_number,
        "fusion_analysis": {
            "id": fusion_analysis.id,
            "analysis_type": fusion_analysis.analysis_type,
            "prediction": fusion_analysis.prediction,
            "risk_score": fusion_analysis.risk_score,
            "risk_level": fusion_analysis.risk_level,
            "created_at": fusion_analysis.created_at.isoformat(),
        },
        "fusion_report": result,
    }
