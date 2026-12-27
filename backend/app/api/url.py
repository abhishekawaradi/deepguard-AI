from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
import json
import logging

from ai_engine.url.detector import analyze_url

from backend.app.database.database import get_db
from backend.app.database.models import Analysis, Case, User
from backend.app.dependencies import get_current_user
from backend.app.services.case_access import get_accessible_case
from backend.app.services.evidence_service import (
    acquire_reference_evidence,
    complete_evidence_analysis,
    mark_evidence_analysis_failed,
)


router = APIRouter(
    prefix="/api/url",
    tags=["URL Scam Detection"],
)

logger = logging.getLogger(__name__)


class URLAnalysisRequest(BaseModel):
    url: str = Field(..., min_length=3, max_length=2048)
    case_id: str | None = None


def _derive_url_risk(result: dict) -> tuple[str | None, float | None, str]:
    """
    Extract persistence fields from the existing URL detector output.
    """

    if not isinstance(result, dict):
        return None, None, "PENDING"

    classification = result.get("ai_classification", {})

    if not isinstance(classification, dict):
        classification = {}

    prediction = classification.get("prediction")

    risk_score = classification.get("risk_score")

    if risk_score is None:
        risk_score = result.get("risk_score")

    if risk_score is None:
        return prediction, None, "PENDING"

    risk_score = float(risk_score)

    risk_level = classification.get("risk_level")

    if risk_level:
        risk_level = str(risk_level).upper()
    elif risk_score >= 70:
        risk_level = "HIGH"
    elif risk_score >= 45:
        risk_level = "MODERATE"
    else:
        risk_level = "LOW"

    return prediction, risk_score, risk_level


@router.post("/analyze")
def analyze_url_endpoint(
    request: URLAnalysisRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    linked_case = None

    if request.case_id:
        linked_case = get_accessible_case(db, case_id=request.case_id, user=current_user, write=True)

        if linked_case is None:
            raise HTTPException(
                status_code=404,
                detail="Specified investigation case was not found.",
            )

    evidence = acquire_reference_evidence(
        db,
        user=current_user,
        case=linked_case,
        modality="URL",
        reference=request.url,
        acquisition_metadata={"source": "analyst_submitted_url", "network_fetch_performed": False},
    )

    try:
        result = analyze_url(request.url)

    except ValueError as exc:
        mark_evidence_analysis_failed(db, evidence=evidence, user=current_user, error=exc)
        raise HTTPException(
            status_code=400,
            detail="Enter a valid URL that includes an http:// or https:// scheme.",
        )

    except Exception as exc:
        logger.exception("URL analysis failed")
        mark_evidence_analysis_failed(db, evidence=evidence, user=current_user, error=exc)
        raise HTTPException(
            status_code=500,
            detail="URL analysis could not be completed. Please retry or contact the system administrator.",
        )

    prediction, risk_score, risk_level = _derive_url_risk(result)

    analysis_record = Analysis(
        case_id=linked_case.id if linked_case else None,
        analysis_type="URL",
        filename=request.url,
        sha256=None,
        prediction=prediction,
        risk_score=risk_score,
        risk_level=risk_level,
        result_json=json.dumps(result, default=str),
    )

    forensic_result = complete_evidence_analysis(
        db,
        evidence=evidence,
        analysis=analysis_record,
        user=current_user,
        report=result,
    )

    return {
        **result,
        "analysis_id": analysis_record.id,
        "case_id": analysis_record.case_id,
        "analysis_type": "URL",
        "sha256": evidence.sha256,
        "prediction": prediction,
        "risk_score": risk_score,
        "risk_level": risk_level,
        "evidence_id": evidence.evidence_id,
        "forensic_result": forensic_result,
    }
