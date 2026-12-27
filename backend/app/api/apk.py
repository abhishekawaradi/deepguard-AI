from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ai_engine.apk.detector import analyze_apk, save_apk_report
from backend.app.database.database import get_db
from backend.app.database.models import Analysis, Case, User
from backend.app.dependencies import get_current_user
from backend.app.services.case_access import get_accessible_case
from backend.app.services.evidence_service import (
    EVIDENCE_VAULT,
    acquire_file_evidence,
    complete_evidence_analysis,
    create_intake_path,
    mark_evidence_analysis_failed,
    private_path,
    remove_intake_file,
    safe_filename,
)
from backend.app.services.upload_service import EmptyUploadError, UploadTooLargeError, stream_upload_to_path


router = APIRouter(prefix="/api/apk", tags=["APK Analysis"])

logger = logging.getLogger(__name__)


BASE_DIR = Path(__file__).resolve().parents[3]
STORAGE_DIR = BASE_DIR / "storage"
APK_STORAGE_DIR = STORAGE_DIR / "apk"
APK_STORAGE_DIR.mkdir(parents=True, exist_ok=True)

MAX_APK_SIZE = 300 * 1024 * 1024


def _derive_apk_result(report: dict) -> tuple[str | None, float | None, str | None]:
    risk = report.get("risk") or {}

    prediction = risk.get("prediction")
    score = risk.get("score")
    risk_level = risk.get("risk_level")

    if score is not None:
        score = float(score)

    return prediction, score, risk_level


@router.post("/upload")
def upload_apk(
    file: UploadFile = File(...),
    case_id: str | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not file.filename:
        raise HTTPException(
            status_code=400,
            detail="No APK file provided.",
        )

    original_filename = safe_filename(file.filename)

    if Path(original_filename).suffix.lower() != ".apk":
        raise HTTPException(
            status_code=400,
            detail="Unsupported file format. Please upload an Android APK file.",
        )

    linked_case = None

    if case_id:
        linked_case = get_accessible_case(db, case_id=case_id, user=current_user, write=True)

        if linked_case is None:
            raise HTTPException(
                status_code=404,
                detail="Specified investigation case was not found.",
            )

    intake_path = create_intake_path(original_filename)
    evidence = None
    try:
        _file_size, uploaded_sha256 = stream_upload_to_path(
            file.file,
            intake_path,
            max_bytes=MAX_APK_SIZE,
        )
        evidence = acquire_file_evidence(
            db,
            user=current_user,
            case=linked_case,
            modality="APK",
            filename=original_filename,
            mime_type=file.content_type,
            source_path=intake_path,
            acquisition_metadata={"declared_mime_type": file.content_type, "analysis_mode": "STATIC_ONLY"},
        )
        if evidence.sha256 != uploaded_sha256:
            raise OSError("The streamed upload hash changed during evidence acquisition.")
        apk_path = private_path(evidence.working_relative_path)
    except UploadTooLargeError as exc:
        raise HTTPException(status_code=413, detail="APK exceeds the 300 MB maximum upload size.") from exc
    except EmptyUploadError as exc:
        raise HTTPException(status_code=400, detail="Uploaded APK is empty.") from exc
    finally:
        remove_intake_file(intake_path)
    sha256 = evidence.sha256

    try:
        report = analyze_apk(apk_path)
    except ValueError as exc:
        mark_evidence_analysis_failed(db, evidence=evidence, user=current_user, error=exc)
        raise HTTPException(
            status_code=400,
            detail="The uploaded APK could not be parsed. Verify that it is a readable Android package.",
        )
    except Exception as exc:
        logger.exception("APK forensic analysis failed")
        mark_evidence_analysis_failed(db, evidence=evidence, user=current_user, error=exc)
        raise HTTPException(
            status_code=500,
            detail="APK forensic analysis could not be completed. Please retry or contact the system administrator.",
        )

    report["original_filename"] = original_filename
    report["storage"] = {
        "apk": f"/api/forensics/evidence/{evidence.evidence_id}/download",
        "report": f"/api/forensics/evidence/{evidence.evidence_id}/analysis-report",
    }

    try:
        report_path = EVIDENCE_VAULT / "analysis" / evidence.evidence_id / "apk_report.json"
        save_apk_report(report, report_path)
        prediction, risk_score, risk_level = _derive_apk_result(report)
        analysis_record = Analysis(
            case_id=linked_case.id if linked_case else None,
            analysis_type="APK",
            filename=original_filename,
            sha256=sha256,
            prediction=prediction,
            risk_score=risk_score,
            risk_level=risk_level,
            result_json=json.dumps(report, default=str),
        )
        forensic_result = complete_evidence_analysis(
            db,
            evidence=evidence,
            analysis=analysis_record,
            user=current_user,
            report=report,
        )
    except Exception as exc:
        db.rollback()
        logger.exception("APK report persistence failed")
        mark_evidence_analysis_failed(db, evidence=evidence, user=current_user, error=exc)
        raise HTTPException(status_code=500, detail="APK report could not be saved. Please retry or contact the system administrator.")

    return {
        "status": "success",
        "message": "APK static forensic analysis completed.",
        "analysis_id": analysis_record.id,
        "case_id": analysis_record.case_id,
        "analysis_type": "APK",
        "filename": original_filename,
        "sha256": sha256,
        "prediction": prediction,
        "risk_score": risk_score,
        "risk_level": risk_level,
        "evidence_id": evidence.evidence_id,
        "forensic_result": forensic_result,
        "report": report,
    }
