import json

import hashlib
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.database.database import get_db
from backend.app.database.models import Analysis, Case, Evidence, ForensicReport, User
from backend.app.dependencies import get_current_user
from backend.app.services.case_access import can_manage_case, get_accessible_case
from backend.app.services.evidence_service import append_custody_event
from backend.app.services.report_service import (
    generate_case_report,
    render_html_report,
    resolve_report_file,
    serialize_report_record,
)
from backend.app.services.report_renderer import create_pdf


router = APIRouter(
    prefix="/api/reports",
    tags=["Reports / Evidence"],
)


class AttachAnalysisRequest(BaseModel):
    case_id: str
    analysis_type: str = Field(..., min_length=2, max_length=50)
    filename: str | None = Field(default=None, max_length=500)
    sha256: str | None = Field(default=None, max_length=64)
    prediction: str | None = Field(default=None, max_length=50)
    risk_score: float | None = None
    risk_level: str | None = Field(default=None, max_length=30)
    result: dict | None = None


class GenerateForensicReportRequest(BaseModel):
    assessment: str = Field(default="INCONCLUSIVE", max_length=40)
    interpretation: str = Field(default="", max_length=12000)


def _owned_report(report_id: str, user: User, db: Session) -> ForensicReport:
    row = db.query(ForensicReport).filter(ForensicReport.report_id == report_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Forensic report not found.")
    case = get_accessible_case(db, case_id=row.case_id, user=user)
    if case is None:
        raise HTTPException(status_code=404, detail="Forensic report not found.")
    return row


@router.post("/case/{case_id}/forensic")
def generate_forensic_case_report(
    case_id: str,
    request: GenerateForensicReportRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = get_accessible_case(db, case_id=case_id, user=current_user, write=True)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found.")
    assessment = request.assessment.upper()
    if assessment not in {
        "NO_SIGNIFICANT_INDICATORS", "CONSISTENT_WITH_AUTHENTIC", "SUSPICIOUS_INDICATORS",
        "LIKELY_MANIPULATED", "INCONCLUSIVE", "INSUFFICIENT_EVIDENCE",
    }:
        raise HTTPException(status_code=422, detail="Select a supported analyst assessment.")
    append_custody_event(
        db,
        action="REPORT_GENERATION_REQUESTED",
        actor=current_user,
        case=case,
        details={"assessment_selected": assessment},
    )
    row = generate_case_report(
        db,
        case=case,
        analyst=current_user,
        analyst_review={"assessment": assessment, "interpretation": request.interpretation},
    )
    append_custody_event(
        db,
        action="REPORT_GENERATED",
        actor=current_user,
        case=case,
        details={"report_id": row.report_id, "json_sha256": row.json_sha256, "pdf_sha256": row.pdf_sha256},
    )
    return {
        "status": "success",
        "report": serialize_report_record(row),
        "json_url": f"/api/reports/{row.report_id}/forensic.json",
        "html_url": f"/api/reports/{row.report_id}/forensic.html",
        "pdf_url": f"/api/reports/{row.report_id}/forensic.pdf",
    }


@router.get("/{report_id}/forensic.html")
def download_forensic_report_html(
    report_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _owned_report(report_id, current_user, db)
    try:
        snapshot_path = resolve_report_file(row.json_relative_path)
        snapshot_bytes = snapshot_path.read_bytes()
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Report JSON snapshot is unavailable.")
    if hashlib.sha256(snapshot_bytes).hexdigest() != row.json_sha256:
        raise HTTPException(status_code=409, detail="Report JSON failed its SHA-256 integrity check.")
    try:
        snapshot = json.loads(snapshot_bytes.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=500, detail="Report snapshot is malformed.")
    content = render_html_report(snapshot)
    observed_hash = hashlib.sha256(content).hexdigest()
    case = db.query(Case).filter(Case.id == row.case_id).first()
    append_custody_event(
        db,
        action="REPORT_EXPORTED",
        actor=current_user,
        case=case,
        details={"report_id": report_id, "format": "HTML", "sha256": observed_hash},
    )
    return HTMLResponse(
        content=content,
        headers={
            "Content-Disposition": f'attachment; filename="{report_id}.html"',
            "X-Content-SHA256": observed_hash,
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{report_id}/forensic.json")
def download_forensic_report_json(
    report_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _owned_report(report_id, current_user, db)
    try:
        path = resolve_report_file(row.json_relative_path)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Report JSON file is unavailable.")
    observed_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    if observed_hash != row.json_sha256:
        raise HTTPException(status_code=409, detail="Report JSON failed its SHA-256 integrity check.")
    case = db.query(Case).filter(Case.id == row.case_id).first()
    append_custody_event(db, action="REPORT_EXPORTED", actor=current_user, case=case, details={"report_id": report_id, "format": "JSON", "sha256": observed_hash})
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail="Report JSON is malformed.")
    return JSONResponse(
        content=payload,
        headers={
            "Content-Disposition": f'attachment; filename="{report_id}.json"',
            "X-Content-SHA256": observed_hash,
        },
    )


@router.get("/{report_id}/forensic.pdf")
def download_forensic_report_pdf(
    report_id: str,
    view: str = Query(default="full", pattern="^(full|summary)$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _owned_report(report_id, current_user, db)
    if view == "summary":
        try:
            snapshot_path = resolve_report_file(row.json_relative_path)
            snapshot_bytes = snapshot_path.read_bytes()
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Report JSON snapshot is unavailable.")
        if hashlib.sha256(snapshot_bytes).hexdigest() != row.json_sha256:
            raise HTTPException(status_code=409, detail="Report JSON failed its SHA-256 integrity check.")
        try:
            snapshot = json.loads(snapshot_bytes.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HTTPException(status_code=500, detail="Report snapshot is malformed.")
        try:
            content = create_pdf(snapshot, audit_mode="summary")
        except Exception as exc:
            raise HTTPException(status_code=500, detail="Summary PDF could not be generated from the report snapshot.") from exc
        observed_hash = hashlib.sha256(content).hexdigest()
        case = db.query(Case).filter(Case.id == row.case_id).first()
        append_custody_event(
            db,
            action="REPORT_EXPORTED",
            actor=current_user,
            case=case,
            details={"report_id": report_id, "format": "PDF", "view": "SUMMARY", "sha256": observed_hash},
        )
        return Response(
            content=content,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{report_id}-summary.pdf"',
                "X-Content-SHA256": observed_hash,
                "X-Report-JSON-SHA256": row.json_sha256,
            },
        )
    try:
        path = resolve_report_file(row.pdf_relative_path)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Report PDF file is unavailable.")
    observed_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    if observed_hash != row.pdf_sha256:
        raise HTTPException(status_code=409, detail="Report PDF failed its SHA-256 integrity check.")
    case = db.query(Case).filter(Case.id == row.case_id).first()
    append_custody_event(db, action="REPORT_EXPORTED", actor=current_user, case=case, details={"report_id": report_id, "format": "PDF", "sha256": observed_hash})
    return FileResponse(path, media_type="application/pdf", filename=f"{report_id}.pdf")


@router.post("/attach")
def attach_analysis_to_case(
    request: AttachAnalysisRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = get_accessible_case(db, case_id=request.case_id, user=current_user, write=True)

    if case is None:
        raise HTTPException(
            status_code=404,
            detail="Case not found.",
        )

    analysis = Analysis(
        case_id=case.id,
        analysis_type=request.analysis_type.strip().upper(),
        filename=request.filename,
        sha256=request.sha256,
        prediction=request.prediction,
        risk_score=request.risk_score,
        risk_level=request.risk_level,
        result_json=(
            json.dumps(request.result)
            if request.result is not None
            else None
        ),
    )

    db.add(analysis)
    db.commit()
    db.refresh(analysis)
    append_custody_event(
        db,
        action="ANALYSIS_ATTACHED_TO_CASE",
        actor=current_user,
        case=case,
        details={"analysis_id": analysis.id, "analysis_type": analysis.analysis_type},
    )

    return {
        "status": "success",
        "message": "Analysis attached to investigation case.",
        "analysis": {
            "id": analysis.id,
            "case_id": analysis.case_id,
            "analysis_type": analysis.analysis_type,
            "filename": analysis.filename,
            "sha256": analysis.sha256,
            "prediction": analysis.prediction,
            "risk_score": analysis.risk_score,
            "risk_level": analysis.risk_level,
            "created_at": analysis.created_at.isoformat(),
        },
    }


@router.get("/case/{case_id}")
def get_case_analyses(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = get_accessible_case(db, case_id=case_id, user=current_user)

    if case is None:
        raise HTTPException(
            status_code=404,
            detail="Case not found.",
        )

    analyses = (
        db.query(Analysis)
        .filter(Analysis.case_id == case.id)
        .order_by(Analysis.created_at.desc())
        .all()
    )
    evidence_by_analysis = {
        row.analysis_id: row
        for row in db.query(Evidence).filter(Evidence.case_id == case.id, Evidence.analysis_id.is_not(None)).all()
    }

    def calibration_fields(analysis: Analysis) -> dict[str, Any]:
        evidence = evidence_by_analysis.get(analysis.id)
        normalized = {}
        if evidence is not None:
            try:
                parsed = json.loads(evidence.normalized_result_json or "{}")
                normalized = parsed if isinstance(parsed, dict) else {}
            except (json.JSONDecodeError, TypeError):
                normalized = {}
        calibration = normalized.get("calibration") if isinstance(normalized.get("calibration"), dict) else {}
        status = normalized.get("calibration_status") or calibration.get("status") or "NOT_CONFIGURED"
        if status == "CALIBRATION_NOT_AVAILABLE":
            status = "NOT_CONFIGURED"
        output = normalized.get("model_output") if isinstance(normalized.get("model_output"), dict) else {}
        raw_probability = output.get("raw_model_probability")
        if isinstance(raw_probability, bool) or not isinstance(raw_probability, (int, float)) or not 0 <= raw_probability <= 1:
            raw_probability = None
        probability = output.get("calibrated_probability")
        if not (
            status == "CALIBRATED"
            and calibration.get("artifact_compatible") is True
            and calibration.get("evaluation_complete") is True
            and isinstance(probability, (int, float))
            and not isinstance(probability, bool)
            and 0 <= probability <= 1
        ):
            probability = None
        return {
            "calibration_status": status,
            "calibration_reason": str(calibration.get("reason") or "Calibration metadata was not recorded for this analysis.")[:200],
            "raw_model_probability": raw_probability,
            "calibrated_probability": probability,
            "calibration_method": calibration.get("method"),
            "calibration_evaluation_sample_count": calibration.get("evaluation_sample_count"),
            "calibration_fit_metrics": calibration.get("fit_metrics"),
            "calibration_evaluation_metrics": calibration.get("metrics"),
        }

    return {
        "status": "success",
        "case_id": case.id,
        "case_number": case.case_number,
        "count": len(analyses),
        "analyses": [
            {
                "id": analysis.id,
                "analysis_type": analysis.analysis_type,
                "filename": analysis.filename,
                "sha256": analysis.sha256,
                "prediction": analysis.prediction,
                "risk_score": analysis.risk_score,
                "risk_level": analysis.risk_level,
                "created_at": analysis.created_at.isoformat(),
                **calibration_fields(analysis),
            }
            for analysis in analyses
        ],
    }


@router.delete("/case/{case_id}")
def clear_case_analysis_history(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete live analysis rows while retaining source and immutable forensic records."""
    case = get_accessible_case(db, case_id=case_id, user=current_user)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found.")
    if not can_manage_case(case, current_user):
        raise HTTPException(status_code=403, detail="Only the case owner or an administrator can clear analysis history.")

    analyses = db.query(Analysis).filter(Analysis.case_id == case.id).all()
    analysis_ids = [analysis.id for analysis in analyses]
    analysis_id_set = set(analysis_ids)
    case_evidence = db.query(Evidence).filter(Evidence.case_id == case.id).all()
    evidence_rows = [
        evidence for evidence in case_evidence
        if evidence.analysis_id in analysis_id_set or evidence.normalized_result_json
    ]
    for evidence in evidence_rows:
        evidence.analysis_id = None
        evidence.analyzed_at = None
        evidence.normalized_result_json = None
        evidence.status = "PRESERVED"
    if evidence_rows:
        # Clear the foreign-key references before deleting their analysis rows.
        db.flush()
    for analysis in analyses:
        db.delete(analysis)
    if analyses or evidence_rows:
        append_custody_event(
            db,
            action="ANALYSIS_HISTORY_CLEARED",
            actor=current_user,
            case=case,
            details={
                "analysis_records_removed": len(analyses),
                "evidence_analysis_outputs_cleared": len(evidence_rows),
                "original_files_preserved": True,
                "report_snapshots_preserved": True,
            },
            commit=False,
        )
        db.commit()

    return {
        "status": "success",
        "message": "Live analysis history cleared. Original evidence, report snapshots, derived artifacts, and custody/audit history remain preserved.",
        "case_id": case.id,
        "deleted_analysis_count": len(analyses),
        "cleared_evidence_output_count": len(evidence_rows),
    }
