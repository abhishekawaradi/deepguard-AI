from pathlib import Path
import json
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ai_engine.provenance.analyzer import analyze_provenance
from backend.app.database.database import get_db
from backend.app.database.models import Analysis, Case, User
from backend.app.dependencies import get_current_user
from backend.app.services.case_access import get_accessible_case
from backend.app.services.evidence_service import (
    acquire_file_evidence,
    complete_evidence_analysis,
    create_intake_path,
    mark_evidence_analysis_failed,
    private_path,
    remove_intake_file,
    safe_filename,
)


router = APIRouter(
    prefix="/api/provenance",
    tags=["Content Provenance"],
)

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parents[3]
STORAGE_DIR = BASE_DIR / "storage" / "provenance"
STORAGE_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".bmp",
    ".tiff",
}

MAX_FILE_SIZE = 50 * 1024 * 1024


def _validate_case(
    case_id: str | None,
    current_user: User,
    db: Session,
):
    if not case_id:
        return None

    case = get_accessible_case(db, case_id=case_id, user=current_user, write=True)

    if case is None:
        raise HTTPException(
            status_code=404,
            detail="Specified investigation case was not found.",
        )

    return case


@router.post("/analyze")
def analyze_provenance_endpoint(
    file: UploadFile = File(...),
    case_id: str | None = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = _validate_case(case_id, current_user, db)

    original_name = safe_filename(file.filename)
    extension = Path(original_name).suffix.lower()

    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=(
                "Unsupported image format. Allowed formats: "
                + ", ".join(sorted(ALLOWED_EXTENSIONS))
            ),
        )

    output_path = create_intake_path(original_name)
    total_size = 0
    evidence = None

    try:
        with output_path.open("wb") as destination:
            while True:
                chunk = file.file.read(1024 * 1024)

                if not chunk:
                    break

                total_size += len(chunk)

                if total_size > MAX_FILE_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail="Uploaded file exceeds the 50 MB limit.",
                    )

                destination.write(chunk)

        evidence = acquire_file_evidence(
            db,
            user=current_user,
            case=case,
            modality="PROVENANCE",
            filename=original_name,
            mime_type=file.content_type,
            source_path=output_path,
            acquisition_metadata={"declared_mime_type": file.content_type},
        )
        working_path = private_path(evidence.working_relative_path)
        remove_intake_file(output_path)

        report = analyze_provenance(working_path)

        assessment = report.get("provenance_assessment", {})

        risk_score = assessment.get("risk_score")
        risk_level = assessment.get("risk_level")

        prediction = (
            "PROVENANCE_INDICATORS_DETECTED"
            if risk_level in {"HIGH", "MODERATE"}
            else "NO_HIGH_PROVENANCE_RISK_INDICATORS_REPORTED"
        )

        analysis_record = Analysis(
            case_id=case.id if case else None,
            analysis_type="PROVENANCE",
            filename=original_name,
            sha256=evidence.sha256,
            prediction=prediction,
            risk_score=risk_score,
            risk_level=risk_level,
            result_json=json.dumps(
                report,
                default=str,
            ),
        )

        forensic_result = complete_evidence_analysis(
            db,
            evidence=evidence,
            analysis=analysis_record,
            user=current_user,
            report=report,
        )

        return {
            "analysis_id": analysis_record.id,
            "case_id": analysis_record.case_id,
            "analysis_type": "PROVENANCE",
            "filename": original_name,
            "prediction": prediction,
            "risk_score": risk_score,
            "risk_level": risk_level,
            "sha256": evidence.sha256,
            "evidence_id": evidence.evidence_id,
            "forensic_result": forensic_result,
            "report": report,
        }

    except HTTPException as exc:
        mark_evidence_analysis_failed(db, evidence=evidence, user=current_user, error=exc)
        raise

    except Exception as exc:
        db.rollback()
        logger.exception("Provenance analysis failed")

        mark_evidence_analysis_failed(db, evidence=evidence, user=current_user, error=exc)

        raise HTTPException(
            status_code=500,
            detail="Provenance analysis could not be completed. Please retry or contact the system administrator.",
        )
    finally:
        remove_intake_file(output_path)
