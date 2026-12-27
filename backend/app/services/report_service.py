"""Versioned, human-readable and machine-readable case reports."""

from __future__ import annotations

import hashlib
import json
import tomllib
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from backend.app.database.models import (
    Analysis,
    AuditLog,
    Case,
    ChainOfCustodyEvent,
    Evidence,
    FindingReview,
    ForensicReport,
    User,
)
from backend.app.services.evidence_service import (
    EVIDENCE_VAULT,
    normalize_analysis,
    serialize_custody_event,
    sha256_file,
    utc_iso,
    verify_custody_events,
)
from backend.app.services.report_renderer import create_pdf, render_html_report
from backend.app.services.review_service import serialize_finding_review


REPORT_VERSION = "2.1"


def _project_version() -> str | None:
    """Read the project version from its existing package metadata."""
    metadata_path = Path(__file__).resolve().parents[3] / "pyproject.toml"
    try:
        project = tomllib.loads(metadata_path.read_text(encoding="utf-8")).get("project", {})
        value = project.get("version") if isinstance(project, dict) else None
        return str(value) if value else None
    except (OSError, tomllib.TOMLDecodeError):
        return None


def _parse_report(analysis: Analysis) -> dict[str, Any]:
    try:
        value = json.loads(analysis.result_json or "{}")
        return value if isinstance(value, dict) else {"raw_result": value}
    except (json.JSONDecodeError, TypeError):
        return {"status": "UNREADABLE_LEGACY_RESULT", "raw_result": "Stored result JSON was malformed."}


def _legacy_normalized(analysis: Analysis, report: dict[str, Any]) -> dict[str, Any]:
    """Represent old rows honestly when they predate evidence identity records."""
    prediction = analysis.prediction or "NOT_REPORTED"
    modality = str(analysis.analysis_type or "").upper()
    if modality in {"URL", "APK", "TEXT", "PROVENANCE"}:
        calibration_status = "NOT_APPLICABLE"
    elif modality in {"VIDEO", "AUDIO", "FUSION"}:
        calibration_status = "INSUFFICIENT_DATA"
    else:
        calibration_status = "NOT_CONFIGURED"
    limitations = [
        "This analysis predates evidence identity and chain-of-custody records.",
        "Original-file preservation and working-copy hashes are unavailable for this legacy record.",
        "Computational findings do not independently establish authenticity, manipulation, fraud, or intent.",
    ]
    return {
        "evidence_id": None,
        "case_id": analysis.case_id,
        "modality": analysis.analysis_type,
        "analysis_status": "LEGACY_RESULT",
        "classification": {
            "label": prediction,
            "model_prediction": prediction,
            "model_score": analysis.risk_score,
            "calibration_status": calibration_status,
        },
        "findings": [],
        "observations": [],
        "supporting_indicators": [],
        "contradicting_indicators": [],
        "non_diagnostic_indicators": [],
        "confidence": {"level": "NOT_VALIDATED", "calibration_status": calibration_status},
        "calibration_status": calibration_status,
        "calibration": {
            "status": calibration_status,
            "artifact_compatible": False,
            "evaluation_complete": False,
            "reason": "This legacy analysis contains no calibration metadata; status reflects the modality's current probability support.",
            "next_action": "Use the modality-specific calibration status and documented prerequisites before interpreting a probability.",
        },
        "evidence_quality": {
            "level": "UNASSESSED",
            "integrity_status": "UNKNOWN",
            "explanation": "No preservation or working-copy record exists for this older analysis.",
        },
        "limitations": limitations,
        "recommendations": ["Obtain and preserve the original source file before further examination."],
        "explainability": report.get("explainable_ai", report.get("explainability", {})),
        "integrity": {
            "algorithm": "SHA-256",
            "submitted_sha256": analysis.sha256,
            "preserved_original_sha256": None,
            "working_copy_sha256": None,
            "status": "UNKNOWN",
        },
        "chain_of_custody": {"status": "NOT_RECORDED"},
        "reproducibility": {"status": "NOT_RECORDED"},
        "model_validation": {"status": "VALIDATION_NOT_AVAILABLE"},
        "source_report": report,
    }


def build_case_report(
    *,
    case: Case,
    analyst: User,
    analyses: list[Analysis],
    evidence_items: list[Evidence],
    custody_events: list[ChainOfCustodyEvent],
    report_id: str,
    generated_at: datetime,
    analyst_review: dict[str, Any] | None = None,
    examiner_reviews: list[FindingReview] | None = None,
    actor_names: dict[str, str] | None = None,
    audit_logs: list[AuditLog] | None = None,
) -> dict[str, Any]:
    evidence_by_analysis = {item.analysis_id: item for item in evidence_items if item.analysis_id}
    normalized_analyses: list[dict[str, Any]] = []
    for analysis in analyses:
        raw = _parse_report(analysis)
        evidence = evidence_by_analysis.get(analysis.id)
        if evidence:
            try:
                stored = json.loads(evidence.normalized_result_json or "")
                normalized = stored if isinstance(stored, dict) else normalize_analysis(analysis, evidence, raw)
            except json.JSONDecodeError:
                normalized = normalize_analysis(analysis, evidence, raw)
        else:
            normalized = _legacy_normalized(analysis, raw)
        normalized_analyses.append({
            "analysis_id": analysis.id,
            "analysis_type": analysis.analysis_type,
            "filename": analysis.filename,
            "created_at": utc_iso(analysis.created_at),
            "prediction": analysis.prediction,
            "risk_score": analysis.risk_score,
            "risk_level": analysis.risk_level,
            "evidence_id": evidence.evidence_id if evidence else None,
            "normalized": normalized,
            "source_report": raw,
        })

    serialized_evidence = []
    for item in evidence_items:
        try:
            metadata = json.loads(item.acquisition_metadata_json or "{}")
        except json.JSONDecodeError:
            metadata = {}
        serialized_evidence.append({
            "evidence_id": item.evidence_id,
            "storage_identifier": item.evidence_id,
            "case_id": item.case_id,
            "analysis_id": item.analysis_id,
            "uploader_id": item.uploader_id,
            "modality": item.modality,
            "original_filename": item.original_filename,
            "mime_type": item.mime_type,
            "extension": item.extension,
            "size_bytes": item.size_bytes,
            "sha256": item.sha256,
            "original_storage_reference": item.original_relative_path,
            "working_copy_reference": item.working_relative_path,
            "acquired_at": utc_iso(item.acquired_at),
            "analyzed_at": utc_iso(item.analyzed_at) if item.analyzed_at else None,
            "status": item.status,
            "reference_value": item.reference_value,
            "acquisition_metadata": metadata,
        })

    events = [serialize_custody_event(item) for item in sorted(custody_events, key=lambda row: (row.timestamp, row.sequence_no))]
    for event in events:
        actor_id = event.get("actor")
        event["actor_name"] = (actor_names or {}).get(actor_id, "SYSTEM/UNKNOWN")
    verification = verify_custody_events(custody_events)
    verification["status"] = (
        "NOT_RECORDED"
        if verification["event_count"] == 0
        else "VALID"
        if verification["valid"]
        else "INVALID"
    )
    audit = [
        {
            "timestamp": utc_iso(item.created_at),
            "action": item.action,
            "actor_name": (actor_names or {}).get(item.user_id, "SYSTEM/UNKNOWN"),
            "resource_type": item.resource_type,
            "resource_id": item.resource_id,
            "status": "RECORDED",
        }
        for item in sorted(audit_logs or [], key=lambda row: (row.created_at, row.id))
    ]

    findings = [
        finding
        for row in normalized_analyses
        for finding in row["normalized"].get("findings", [])
    ]
    serialized_reviews = [serialize_finding_review(item) for item in examiner_reviews or []]
    latest_reviewer_decisions: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for item in serialized_reviews:
        reviewer = str(item.get("reviewer_user_id") or item.get("reviewer_username"))
        key = (str(item.get("evidence_id")), str(item.get("finding_id")))
        latest_reviewer_decisions.setdefault(key, {})[reviewer] = item
    disagreements = [
        {"evidence_id": key[0], "finding_id": key[1], "decisions": sorted({row["decision"] for row in reviewers.values()})}
        for key, reviewers in latest_reviewer_decisions.items()
        if len({row["decision"] for row in reviewers.values()}) > 1
    ]
    limitations = list(dict.fromkeys(
        limitation
        for row in normalized_analyses
        for limitation in row["normalized"].get("limitations", [])
        if isinstance(limitation, str) and limitation.strip()
    ))
    if not normalized_analyses:
        limitations.append("No analysis records were available when this report was generated.")
    if not verification["valid"]:
        limitations.append("The supplied chain-of-custody snapshot failed verification; review the listed event integrity problems.")
    limitations.append("This computational forensic assessment is an investigative aid and is not legally conclusive proof.")

    review = analyst_review or {}
    controlled_assessments = {
        "NO_SIGNIFICANT_INDICATORS",
        "CONSISTENT_WITH_AUTHENTIC",
        "SUSPICIOUS_INDICATORS",
        "LIKELY_MANIPULATED",
        "INCONCLUSIVE",
        "INSUFFICIENT_EVIDENCE",
    }
    selected_assessment = str(review.get("assessment") or "INCONCLUSIVE").upper()
    if selected_assessment not in controlled_assessments:
        selected_assessment = "INCONCLUSIVE"
    interpretation = str(review.get("interpretation") or "").strip()[:12000]
    reviewed = bool(interpretation)
    final_assessment = selected_assessment if reviewed else "INCONCLUSIVE"
    conclusion_text = interpretation if reviewed else (
        "No analyst interpretation was supplied. Automated outputs are retained as observations and model results; they do not independently establish authenticity or manipulation."
    )

    modalities = list(dict.fromkeys(row["analysis_type"] for row in normalized_analyses))
    fusion = next((row["source_report"] for row in normalized_analyses if row["analysis_type"].upper() == "FUSION"), None)
    generated_iso = utc_iso(generated_at)
    major_supporting = [item["observation"] for item in findings if item.get("effect") == "SUPPORTING"][:10]
    major_contradicting = [item["observation"] for item in findings if item.get("effect") == "CONTRADICTING"][:10]
    evidence_quality_levels = [row["normalized"].get("evidence_quality", {}).get("level") for row in normalized_analyses]
    evidence_quality = "UNASSESSED" if not evidence_quality_levels or any(level == "UNASSESSED" for level in evidence_quality_levels) else "NOT_REPORTED"
    modality_calibration = [
        {
            "analysis_id": row["analysis_id"],
            "modality": row["analysis_type"],
            "calibration": row["normalized"].get("calibration", {"status": "NOT_CONFIGURED"}),
        }
        for row in normalized_analyses
    ]

    return {
        "report_version": REPORT_VERSION,
        "software_version": _project_version(),
        "report_id": report_id,
        "report_status": "GENERATED",
        "generated_at": generated_iso,
        "confidentiality": "CONFIDENTIAL — INVESTIGATIVE MATERIAL",
        "case": {
            "case_id": case.id,
            "case_number": case.case_number,
            "title": case.title,
            "description": case.description,
            "status": case.status,
            "priority": case.priority,
            "owner_id": case.owner_id,
            "created_at": utc_iso(case.created_at),
            "updated_at": utc_iso(case.updated_at),
        },
        "analyst": {
            "user_id": analyst.id,
            "username": analyst.username,
            "email": analyst.email,
        },
        "executive_summary": {
            "evidence_examined": len(serialized_evidence),
            "analysis_records": len(normalized_analyses),
            "modalities_analyzed": modalities,
            "overall_assessment": final_assessment,
            "assessment_source": "ANALYST_REVIEW" if reviewed else "AUTOMATED_DEFAULT_INCONCLUSIVE",
            "evidence_quality": evidence_quality,
            "confidence": "NOT_VALIDATED",
            "major_supporting_indicators": major_supporting,
            "major_contradicting_indicators": major_contradicting,
            "limitations": limitations[:20],
        },
        "evidence": serialized_evidence,
        "integrity": [row["normalized"].get("integrity", {}) for row in normalized_analyses],
        "chain_of_custody": {
            "events": events,
            "verification": verification,
        },
        "audit": audit,
        "analysis": normalized_analyses,
        "findings": findings,
        "examiner_finding_reviews": serialized_reviews,
        "examiner_review_summary": {
            "review_count": len(serialized_reviews),
            "reviewed_finding_count": len({(row["evidence_id"], row["finding_id"]) for row in serialized_reviews}),
            "disagreement_count": len(disagreements),
            "disagreements": disagreements,
            "ai_findings_preserved": True,
        },
        "fusion": fusion or {
            "status": "NOT_AVAILABLE",
            "note": "No persisted case fusion report was present in the case records at report generation time.",
        },
        "explainability": [row["normalized"].get("explainability", {}) for row in normalized_analyses],
        "confidence": {
            "status": "NOT_VALIDATED",
            "calibration_status": "INSUFFICIENT_DATA",
            "modality_calibration": modality_calibration,
            "note": "Case-level confidence is not calibrated: no joint case-level probability model is configured. Any modality-specific calibrated output is listed with its own analysis and does not establish forensic certainty.",
        },
        "uncertainty": list(dict.fromkeys([
            "Case-level confidence is not calibrated; no joint case-level probability model has been independently evaluated.",
            "Evidence quality is unassessed unless a validated quality procedure is reported.",
            *[limitation for row in normalized_analyses for limitation in row["normalized"].get("limitations", []) if isinstance(limitation, str)],
        ])),
        "limitations": limitations,
        "recommendations": list(dict.fromkeys(
            recommendation
            for row in normalized_analyses
            for recommendation in row["normalized"].get("recommendations", [])
            if isinstance(recommendation, str)
        )) or ["Obtain original source material and arrange qualified expert review."],
        "conclusion": {
            "assessment": final_assessment,
            "source": "Analyst-provided interpretation" if reviewed else "Conservative automated default",
            "reviewer_user_id": analyst.id if reviewed else None,
            "interpretation": conclusion_text,
            "basis": "The source analyses, preserved evidence references, and limitations in this report.",
        },
        "model_validation": [row["normalized"].get("model_validation", {}) for row in normalized_analyses],
        "reproducibility": [row["normalized"].get("reproducibility", {}) for row in normalized_analyses],
    }


def generate_case_report(
    db: Session,
    *,
    case: Case,
    analyst: User,
    analyst_review: dict[str, Any] | None = None,
) -> ForensicReport:
    generated_at = datetime.now(timezone.utc)
    report_id = f"DG-RPT-{uuid.uuid4().hex[:12].upper()}"
    analyses = (
        db.query(Analysis)
        .filter(Analysis.case_id == case.id)
        .order_by(Analysis.created_at.asc(), Analysis.id.asc())
        .all()
    )
    evidence_items = (
        db.query(Evidence)
        .filter(Evidence.case_id == case.id)
        .order_by(Evidence.acquired_at.asc(), Evidence.evidence_id.asc())
        .all()
    )
    custody_events = (
        db.query(ChainOfCustodyEvent)
        .filter(ChainOfCustodyEvent.case_id == case.id)
        .order_by(ChainOfCustodyEvent.timestamp.asc(), ChainOfCustodyEvent.sequence_no.asc())
        .all()
    )
    examiner_reviews = (
        db.query(FindingReview)
        .filter(FindingReview.case_id == case.id)
        .order_by(FindingReview.created_at.asc(), FindingReview.review_id.asc())
        .all()
    )
    audit_resource_ids = {case.id, *(item.evidence_id for item in evidence_items)}
    audit_logs = (
        db.query(AuditLog)
        .filter(AuditLog.resource_id.in_(audit_resource_ids))
        .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
        .all()
    )
    actor_ids = {event.actor_user_id for event in custody_events if event.actor_user_id}
    actor_ids.update(item.user_id for item in audit_logs if item.user_id)
    actor_ids.update(item.reviewer_user_id for item in examiner_reviews if item.reviewer_user_id)
    actor_ids.add(analyst.id)
    actor_names = {
        user.id: user.username
        for user in db.query(User).filter(User.id.in_(actor_ids)).all()
    } if actor_ids else {}
    report = build_case_report(
        case=case,
        analyst=analyst,
        analyses=analyses,
        evidence_items=evidence_items,
        custody_events=custody_events,
        report_id=report_id,
        generated_at=generated_at,
        analyst_review=analyst_review,
        examiner_reviews=examiner_reviews,
        actor_names=actor_names,
        audit_logs=audit_logs,
    )
    json_content = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2, default=str)
    pdf_content = create_pdf(report)
    output_dir = EVIDENCE_VAULT / "reports" / case.id
    output_dir.mkdir(parents=True, exist_ok=True)
    json_name = f"{report_id}.json"
    pdf_name = f"{report_id}.pdf"
    json_path = output_dir / json_name
    pdf_path = output_dir / pdf_name
    json_path.write_text(json_content, encoding="utf-8", newline="\n")
    pdf_path.write_bytes(pdf_content)
    relative_json = (Path("reports") / case.id / json_name).as_posix()
    relative_pdf = (Path("reports") / case.id / pdf_name).as_posix()
    row = ForensicReport(
        report_id=report_id,
        case_id=case.id,
        generated_by=analyst.id,
        report_version=REPORT_VERSION,
        generated_at=generated_at,
        report_json=json_content,
        json_sha256=hashlib.sha256(json_content.encode("utf-8")).hexdigest(),
        pdf_sha256=hashlib.sha256(pdf_content).hexdigest(),
        json_relative_path=relative_json,
        pdf_relative_path=relative_pdf,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def resolve_report_file(relative_path: str) -> Path:
    candidate = (EVIDENCE_VAULT / relative_path).resolve()
    if EVIDENCE_VAULT.resolve() not in candidate.parents or not candidate.is_file():
        raise FileNotFoundError("The requested forensic report file is unavailable.")
    return candidate


def serialize_report_record(row: ForensicReport) -> dict[str, Any]:
    return {
        "report_id": row.report_id,
        "case_id": row.case_id,
        "report_version": row.report_version,
        "generated_at": utc_iso(row.generated_at),
        "json_sha256": row.json_sha256,
        "pdf_sha256": row.pdf_sha256,
    }
