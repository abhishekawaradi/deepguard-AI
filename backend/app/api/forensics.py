from __future__ import annotations

import json
import hashlib
import shutil
import tempfile
import zipfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.database.database import get_db
from backend.app.database.models import Analysis, Case, ChainOfCustodyEvent, Evidence, FindingReview, ForensicReport, User
from backend.app.dependencies import get_current_user
from backend.app.services.case_access import get_accessible_case
from backend.app.services import evidence_service, report_service
from backend.app.services.package_signing import PackageSigningError, load_export_signing_key, sign_manifest
from backend.app.services.review_service import finding_review_hash, serialize_finding_review
from backend.app.services.evidence_service import (
    append_custody_event,
    canonical_json,
    private_path,
    safe_filename,
    serialize_custody_event,
    serialize_evidence,
    sha256_file,
    verify_custody_events,
)


router = APIRouter(prefix="/api/forensics", tags=["Forensic Evidence"])


class FindingReviewRequest(BaseModel):
    finding_id: str = Field(min_length=1, max_length=120)
    decision: Literal["ACCEPTED", "REJECTED", "CORRECTED"]
    rationale: str = Field(min_length=8, max_length=8000)
    corrected_text: str | None = Field(default=None, max_length=4000)


def _owned_case(case_id: str, user: User, db: Session) -> Case:
    case = get_accessible_case(db, case_id=case_id, user=user)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found.")
    return case


def _owned_evidence(evidence_id: str, user: User, db: Session) -> Evidence:
    evidence = db.query(Evidence).filter(Evidence.evidence_id == evidence_id).first()
    if evidence is None:
        raise HTTPException(status_code=404, detail="Evidence not found.")
    if evidence.case_id:
        _owned_case(evidence.case_id, user, db)
    elif evidence.uploader_id != user.id:
        raise HTTPException(status_code=404, detail="Evidence not found.")
    return evidence


@router.get("/cases/{case_id}/reviews")
def list_case_finding_reviews(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = _owned_case(case_id, current_user, db)
    rows = (
        db.query(FindingReview)
        .filter(FindingReview.case_id == case.id)
        .order_by(FindingReview.created_at.asc(), FindingReview.review_id.asc())
        .all()
    )
    serialized = [serialize_finding_review(row) for row in rows]
    by_finding: dict[tuple[str, str], dict[str, dict]] = {}
    for review in serialized:
        key = (review["evidence_id"], review["finding_id"])
        reviewer_key = review["reviewer_user_id"] or review["reviewer_username"]
        by_finding.setdefault(key, {})[reviewer_key] = review
    disagreements = []
    for (evidence_id, finding_id), latest_by_reviewer in by_finding.items():
        decisions = {row["decision"] for row in latest_by_reviewer.values()}
        if len(decisions) > 1:
            disagreements.append({
                "evidence_id": evidence_id,
                "finding_id": finding_id,
                "reviewer_decisions": [
                    {"reviewer_username": row["reviewer_username"], "decision": row["decision"], "review_id": row["review_id"]}
                    for row in latest_by_reviewer.values()
                ],
            })
    return {
        "case_id": case.id,
        "count": len(serialized),
        "integrity_issue_count": sum(not row["integrity_valid"] for row in serialized),
        "disagreement_count": len(disagreements),
        "disagreements": disagreements,
        "reviews": serialized,
        "history_is_append_only_at_api_level": True,
    }


@router.post("/evidence/{evidence_id}/reviews", status_code=201)
def create_finding_review(
    evidence_id: str,
    request: FindingReviewRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    evidence = db.query(Evidence).filter(Evidence.evidence_id == evidence_id).first()
    if evidence is None or not evidence.case_id:
        raise HTTPException(status_code=404, detail="Case-linked finding not found.")
    case = get_accessible_case(db, case_id=evidence.case_id, user=current_user, write=True)
    if case is None:
        raise HTTPException(status_code=404, detail="Case-linked finding not found.")
    rationale = request.rationale.strip()
    corrected_text = request.corrected_text.strip() if request.corrected_text else None
    if len(rationale) < 8:
        raise HTTPException(status_code=422, detail="Provide a written rationale of at least 8 characters.")
    if request.decision == "CORRECTED" and not corrected_text:
        raise HTTPException(status_code=422, detail="A corrected finding text is required for a correction.")
    if request.decision != "CORRECTED" and corrected_text:
        raise HTTPException(status_code=422, detail="Corrected text is only valid for a CORRECTED decision.")

    try:
        normalized = json.loads(evidence.normalized_result_json or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=409, detail="Stored normalized findings are malformed.") from exc
    findings = normalized.get("findings") if isinstance(normalized, dict) else None
    finding = next((item for item in findings or [] if isinstance(item, dict) and item.get("finding_id") == request.finding_id), None)
    if finding is None:
        raise HTTPException(status_code=404, detail="Finding not found in the preserved analysis snapshot.")

    original_json = canonical_json(finding)
    review_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc)
    row = FindingReview(
        review_id=review_id,
        case_id=case.id,
        case_number_snapshot=case.case_number,
        evidence_id=evidence.evidence_id,
        analysis_id=evidence.analysis_id,
        finding_id=request.finding_id,
        finding_sha256=hashlib.sha256(original_json.encode("utf-8")).hexdigest(),
        decision=request.decision,
        original_finding_json=original_json,
        corrected_text=corrected_text,
        rationale=rationale,
        reviewer_user_id=current_user.id,
        reviewer_username=current_user.username,
        created_at=created_at,
        review_hash="",
    )
    row.review_hash = finding_review_hash(row)
    db.add(row)
    append_custody_event(
        db,
        action="EXAMINER_FINDING_REVIEWED",
        actor=current_user,
        case=case,
        evidence=evidence,
        details={
            "review_id": row.review_id,
            "finding_id": row.finding_id,
            "decision": row.decision,
            "finding_sha256": row.finding_sha256,
            "review_hash": row.review_hash,
            "ai_finding_preserved": True,
        },
        commit=False,
    )
    db.commit()
    db.refresh(row)
    return {"review": serialize_finding_review(row), "ai_finding_modified": False}


@router.get("/cases/{case_id}/evidence")
def list_case_evidence(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = _owned_case(case_id, current_user, db)
    append_custody_event(db, action="EVIDENCE_LIST_VIEWED", actor=current_user, case=case)
    rows = (
        db.query(Evidence)
        .filter(Evidence.case_id == case.id)
        .order_by(Evidence.acquired_at.asc(), Evidence.evidence_id.asc())
        .all()
    )
    return {"case_id": case.id, "count": len(rows), "evidence": [serialize_evidence(row) for row in rows]}


@router.get("/cases/{case_id}/chain")
def get_case_chain(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = _owned_case(case_id, current_user, db)
    append_custody_event(db, action="CHAIN_VIEWED", actor=current_user, case=case)
    events = (
        db.query(ChainOfCustodyEvent)
        .filter(ChainOfCustodyEvent.case_id == case.id)
        .order_by(ChainOfCustodyEvent.timestamp.asc(), ChainOfCustodyEvent.sequence_no.asc())
        .all()
    )
    actor_ids = {event.actor_user_id for event in events if event.actor_user_id}
    actors = {row.id: row.username for row in db.query(User).filter(User.id.in_(actor_ids)).all()} if actor_ids else {}
    serialized = []
    for event in events:
        item = serialize_custody_event(event)
        item["actor_name"] = actors.get(event.actor_user_id, "SYSTEM/UNKNOWN")
        serialized.append(item)
    return {"case_id": case.id, "count": len(serialized), "verification": verify_custody_events(events), "events": serialized}


@router.get("/cases/{case_id}/chain/verify")
def verify_case_chain(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = _owned_case(case_id, current_user, db)
    append_custody_event(db, action="CHAIN_VERIFICATION_REQUESTED", actor=current_user, case=case)
    events = db.query(ChainOfCustodyEvent).filter(ChainOfCustodyEvent.case_id == case.id).all()
    return {"case_id": case.id, "verification": verify_custody_events(events)}


@router.get("/cases/{case_id}/export.zip")
def export_case_bundle(
    case_id: str,
    include_originals: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Export a hash-indexed case snapshot, optionally including verified originals."""
    case = _owned_case(case_id, current_user, db)
    try:
        signing_key = load_export_signing_key()
    except PackageSigningError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    evidence_rows = (
        db.query(Evidence)
        .filter(Evidence.case_id == case.id)
        .order_by(Evidence.acquired_at.asc(), Evidence.evidence_id.asc())
        .all()
    )
    analysis_rows = (
        db.query(Analysis)
        .filter(Analysis.case_id == case.id)
        .order_by(Analysis.created_at.asc(), Analysis.id.asc())
        .all()
    )
    report_rows = (
        db.query(ForensicReport)
        .filter(ForensicReport.case_id == case.id)
        .order_by(ForensicReport.generated_at.asc(), ForensicReport.report_id.asc())
        .all()
    )
    review_rows = (
        db.query(FindingReview)
        .filter(FindingReview.case_id == case.id)
        .order_by(FindingReview.created_at.asc(), FindingReview.review_id.asc())
        .all()
    )

    preserved_files: list[tuple[Evidence, Path, str]] = []
    total_original_bytes = 0
    if include_originals:
        for evidence in evidence_rows:
            if evidence.modality == "URL":
                continue
            source_path = private_path(evidence.original_relative_path)
            if source_path is None or not source_path.is_file():
                raise HTTPException(status_code=409, detail=f"Preserved original is unavailable for evidence {evidence.evidence_id}.")
            observed_hash = sha256_file(source_path)
            if observed_hash != evidence.sha256:
                raise HTTPException(status_code=409, detail=f"Preserved original failed its SHA-256 integrity check for evidence {evidence.evidence_id}.")
            total_original_bytes += source_path.stat().st_size
            if total_original_bytes > 1024 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="Case export exceeds the 1 GB original-evidence package limit.")
            stored_name = safe_filename(evidence.original_filename)
            archive_path = f"originals/{evidence.evidence_id}/{stored_name}"
            preserved_files.append((evidence, source_path, archive_path))

    payloads: dict[str, bytes] = {}
    case_snapshot = {
        "case_id": case.id,
        "case_number": case.case_number,
        "title": case.title,
        "description": case.description,
        "status": case.status,
        "priority": case.priority,
        "created_at": evidence_service.utc_iso(case.created_at),
        "updated_at": evidence_service.utc_iso(case.updated_at),
        "archived_at": evidence_service.utc_iso(case.archived_at) if case.archived_at else None,
        "owner_id": case.owner_id,
    }
    payloads["case.json"] = json.dumps(case_snapshot, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")

    included_originals = {evidence.evidence_id: archive_path for evidence, _path, archive_path in preserved_files}
    evidence_manifest = []
    for evidence in evidence_rows:
        evidence_manifest.append({
            "evidence_id": evidence.evidence_id,
            "case_id": evidence.case_id,
            "modality": evidence.modality,
            "original_filename": evidence.original_filename,
            "mime_type": evidence.mime_type,
            "size_bytes": evidence.size_bytes,
            "sha256": evidence.sha256,
            "acquired_at": evidence_service.utc_iso(evidence.acquired_at),
            "analyzed_at": evidence_service.utc_iso(evidence.analyzed_at) if evidence.analyzed_at else None,
            "status": evidence.status,
            "analysis_id": evidence.analysis_id,
            "included_original_path": included_originals.get(evidence.evidence_id),
            "raw_url_value_included": False,
        })
    payloads["evidence/manifest.json"] = json.dumps(evidence_manifest, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
    payloads["reviews/finding_review_history.json"] = json.dumps({
        "case_id": case.id,
        "review_count": len(review_rows),
        "ai_findings_are_preserved": True,
        "reviews": [serialize_finding_review(row) for row in review_rows],
    }, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")

    for analysis in analysis_rows:
        try:
            result = json.loads(analysis.result_json or "{}")
        except json.JSONDecodeError:
            result = {"status": "MALFORMED_STORED_REPORT", "message": "Stored analysis JSON could not be parsed."}
        analysis_snapshot = {
            "analysis_id": analysis.id,
            "case_id": analysis.case_id,
            "analysis_type": analysis.analysis_type,
            "filename": analysis.filename,
            "sha256": analysis.sha256,
            "prediction": analysis.prediction,
            "risk_score": analysis.risk_score,
            "risk_level": analysis.risk_level,
            "created_at": evidence_service.utc_iso(analysis.created_at),
            "result": result,
        }
        payloads[f"analyses/{safe_filename(analysis.id)}.json"] = json.dumps(analysis_snapshot, ensure_ascii=False, sort_keys=True, indent=2, default=str).encode("utf-8")

    for report in report_rows:
        report_bytes = report.report_json.encode("utf-8")
        if hashlib.sha256(report_bytes).hexdigest() != report.json_sha256:
            raise HTTPException(status_code=409, detail=f"Forensic report {report.report_id} failed its SHA-256 integrity check.")
        payloads[f"reports/{safe_filename(report.report_id)}.json"] = report_bytes
        try:
            pdf_path = report_service.resolve_report_file(report.pdf_relative_path)
        except FileNotFoundError:
            raise HTTPException(status_code=409, detail=f"Forensic report PDF {report.report_id} is unavailable.")
        pdf_bytes = pdf_path.read_bytes()
        pdf_digest = hashlib.sha256(pdf_bytes).hexdigest()
        if pdf_digest != report.pdf_sha256:
            raise HTTPException(status_code=409, detail=f"Forensic report PDF {report.report_id} failed its SHA-256 integrity check.")
        payloads[f"reports/{safe_filename(report.report_id)}.pdf"] = pdf_bytes

    append_custody_event(
        db,
        action="CASE_PACKAGE_EXPORT_REQUESTED",
        actor=current_user,
        case=case,
        details={
            "include_originals": include_originals,
            "evidence_count": len(evidence_rows),
            "analysis_count": len(analysis_rows),
            "report_count": len(report_rows),
            "finding_review_count": len(review_rows),
            "signature_status": "SIGNED" if signing_key else "UNSIGNED",
            "signing_key_sha256": signing_key[1] if signing_key else None,
        },
    )
    events = (
        db.query(ChainOfCustodyEvent)
        .filter(ChainOfCustodyEvent.case_id == case.id)
        .order_by(ChainOfCustodyEvent.timestamp.asc(), ChainOfCustodyEvent.sequence_no.asc())
        .all()
    )
    actor_ids = {event.actor_user_id for event in events if event.actor_user_id}
    actors = {row.id: row.username for row in db.query(User).filter(User.id.in_(actor_ids)).all()} if actor_ids else {}
    serialized_events = []
    for event in events:
        item = serialize_custody_event(event)
        item["actor_name"] = actors.get(event.actor_user_id, "SYSTEM/UNKNOWN")
        serialized_events.append(item)
    chain_verification = verify_custody_events(events)
    payloads["custody/chain.json"] = json.dumps({
        "case_id": case.id,
        "snapshot_event_count": len(serialized_events),
        "verification": chain_verification,
        "events": serialized_events,
    }, ensure_ascii=False, sort_keys=True, indent=2, default=str).encode("utf-8")

    readme = (
        "DeepGuard AI case export\n"
        "========================\n"
        "This ZIP contains a case snapshot, examiner review history, and bundle_manifest.json. Verify each listed member with scripts/verify_case_package.py.\n"
        f"Manifest signature status: {'SIGNED (Ed25519; verify with a separately trusted public key)' if signing_key else 'UNSIGNED (member hashes only)'}\n"
        "The custody chain is a snapshot; local signatures do not independently anchor the database history.\n"
        "Original evidence is present only when the export request explicitly included it. URL reference values are never included.\n"
        "Automated model outputs and heuristic indicators are decision-support information, not proof of authenticity or manipulation.\n"
    ).encode("utf-8")
    payloads["README.txt"] = readme

    entry_records = []
    for archive_path, content in sorted(payloads.items()):
        entry_records.append({"path": archive_path, "size_bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()})
    for evidence, source_path, archive_path in preserved_files:
        entry_records.append({"path": archive_path, "size_bytes": source_path.stat().st_size, "sha256": evidence.sha256})
    bundle_manifest = {
        "schema_version": "1.0",
        "case": {"case_id": case.id, "case_number": case.case_number, "title": case.title},
        "generated_at": evidence_service.utc_iso(),
        "include_originals": include_originals,
        "chain_verification": chain_verification,
        "entries": entry_records,
        "signature": {
            "status": "SIGNED" if signing_key else "UNSIGNED",
            "algorithm": "Ed25519" if signing_key else None,
            "detached_signature_path": "bundle_signature.json" if signing_key else None,
            "public_key_sha256": signing_key[1] if signing_key else None,
            "verification_requires_separately_trusted_public_key": bool(signing_key),
        },
        "limitations": [
            "The manifest hashes describe the listed package entries; the manifest and detached signature are verified separately.",
            "A valid custody-chain snapshot does not prove that the database was never altered before export or that its final event was not removed.",
            "URL reference values are deliberately excluded from the package.",
            "Model outputs and heuristic indicators are not calibrated forensic conclusions unless the record explicitly documents that state.",
        ],
    }
    manifest_bytes = json.dumps(bundle_manifest, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    signature_bytes = None
    if signing_key:
        signature_bytes = json.dumps(
            sign_manifest(manifest_bytes, signing_key[0], signing_key[1]),
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
        ).encode("utf-8")

    export_root = Path(evidence_service.EVIDENCE_VAULT) / "exports"
    export_root.mkdir(parents=True, exist_ok=True)
    export_directory = Path(tempfile.mkdtemp(prefix="case-package-", dir=export_root))
    package_path = export_directory / f"{safe_filename(case.case_number)}.zip"
    try:
        with zipfile.ZipFile(package_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for archive_path, content in sorted(payloads.items()):
                archive.writestr(archive_path, content)
            for _evidence, source_path, archive_path in preserved_files:
                archive.write(source_path, archive_path)
            archive.writestr("bundle_manifest.json", manifest_bytes)
            if signature_bytes is not None:
                archive.writestr("bundle_signature.json", signature_bytes)
        with zipfile.ZipFile(package_path, "r") as archive:
            for entry in entry_records:
                digest = hashlib.sha256()
                with archive.open(entry["path"], "r") as member:
                    for chunk in iter(lambda: member.read(1024 * 1024), b""):
                        digest.update(chunk)
                if digest.hexdigest() != entry["sha256"]:
                    raise HTTPException(status_code=500, detail="Generated case package failed its internal hash verification.")
    except Exception:
        shutil.rmtree(export_directory, ignore_errors=True)
        raise

    return FileResponse(
        package_path,
        media_type="application/zip",
        filename=f"{safe_filename(case.case_number)}-evidence-package.zip",
        headers={
            "X-Bundle-Manifest-SHA256": manifest_hash,
            "X-Bundle-Signature-Status": "SIGNED" if signing_key else "UNSIGNED",
            **({"X-Bundle-Signing-Key-SHA256": signing_key[1]} if signing_key else {}),
        },
        background=BackgroundTask(shutil.rmtree, export_directory, ignore_errors=True),
    )


@router.get("/evidence/{evidence_id}/download")
def download_original_evidence(
    evidence_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    evidence = _owned_evidence(evidence_id, current_user, db)
    path = private_path(evidence.original_relative_path)
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Preserved original file is unavailable.")
    observed_hash = sha256_file(path)
    action_details = {"filename": evidence.original_filename, "observed_sha256": observed_hash}
    if observed_hash != evidence.sha256:
        action_details["outcome"] = "INTEGRITY_MISMATCH"
        append_custody_event(db, action="EVIDENCE_DOWNLOAD_BLOCKED", actor=current_user, evidence=evidence, details=action_details)
        raise HTTPException(status_code=409, detail="Preserved evidence failed its SHA-256 integrity check.")
    action_details["outcome"] = "INTEGRITY_VERIFIED"
    append_custody_event(db, action="EVIDENCE_DOWNLOADED", actor=current_user, evidence=evidence, details=action_details)
    return FileResponse(path, media_type="application/octet-stream", filename=evidence.original_filename)


@router.get("/evidence/{evidence_id}/analysis-report")
def get_evidence_analysis_report(
    evidence_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    evidence = _owned_evidence(evidence_id, current_user, db)
    if not evidence.analysis_id:
        raise HTTPException(status_code=404, detail="No completed analysis report is available.")
    analysis = db.query(Analysis).filter(Analysis.id == evidence.analysis_id).first()
    if analysis is None:
        raise HTTPException(status_code=404, detail="Analysis record not found.")
    append_custody_event(db, action="ANALYSIS_REPORT_VIEWED", actor=current_user, evidence=evidence, details={"analysis_id": analysis.id})
    try:
        report = json.loads(analysis.result_json or "{}")
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail="Stored analysis report is malformed.")
    return JSONResponse(content=report)
