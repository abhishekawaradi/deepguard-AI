"""Autonomous AI triage, live SSE progress, watch-inbox ingestion, threat graph, and benchmark lab API."""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from PIL import Image, ImageDraw
from sqlalchemy.orm import Session

from ai_engine.audio.classifier import MODEL_PATH as AUDIO_MODEL_PATH
from ai_engine.models.deepfake_classifier import _get_classifier
from backend.app.database.database import SessionLocal, get_db
from backend.app.database.models import Analysis, AutomationJob, Case, Evidence, User
from backend.app.dependencies import get_current_user
from backend.app.services.automation_orchestrator import (
    WATCH_INBOX_DIR,
    WATCH_PROCESSED_DIR,
    build_case_ioc_graph,
    enqueue_triage_job,
    serialize_automation_job,
)
from backend.app.services.case_access import get_accessible_case
from backend.app.services.evidence_service import safe_filename
from backend.app.services.upload_service import EmptyUploadError, UploadTooLargeError, stream_upload_to_path
from threat_intelligence.threat_engine import analyze_threat_intelligence


router = APIRouter(prefix="/api/automation", tags=["Autonomous AI Automation"])
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parents[3]
MAX_BATCH_FILES = 10
MAX_FILE_BYTES = 50 * 1024 * 1024


def _json_loads(raw: str | None, fallback: Any) -> Any:
    try:
        return json.loads(raw) if raw else fallback
    except (json.JSONDecodeError, TypeError):
        return fallback


def _accessible_job(db: Session, job_id: str, user: User) -> AutomationJob:
    job = db.query(AutomationJob).filter(AutomationJob.id == job_id).first()
    if job is None:
        raise HTTPException(status_code=404, detail="Automation job not found.")
    if job.owner_id == user.id:
        return job
    if job.case_id and get_accessible_case(db, case_id=job.case_id, user=user) is not None:
        return job
    raise HTTPException(status_code=404, detail="Automation job not found.")


def _stage_uploads(files: list[UploadFile] | None) -> list[dict[str, str]]:
    uploads = [item for item in (files or []) if item is not None and item.filename]
    if len(uploads) > MAX_BATCH_FILES:
        raise HTTPException(status_code=400, detail=f"Submit at most {MAX_BATCH_FILES} files per triage run.")
    staged: list[dict[str, str]] = []
    if not uploads:
        return staged
    stage_dir = Path(tempfile.mkdtemp(prefix="dg-stage-"))
    try:
        for item in uploads:
            clean = safe_filename(item.filename)
            dest = stage_dir / f"{uuid.uuid4().hex[:8]}_{clean}"
            try:
                stream_upload_to_path(item.file, dest, max_bytes=MAX_FILE_BYTES)
            except EmptyUploadError as exc:
                raise HTTPException(status_code=400, detail=f"Uploaded file '{clean}' is empty.") from exc
            except UploadTooLargeError as exc:
                raise HTTPException(status_code=413, detail=f"Uploaded file '{clean}' exceeds 50 MB.") from exc
            staged.append({"filename": clean, "path": str(dest)})
    except Exception:
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise
    return staged


@router.post("/triage", status_code=status.HTTP_202_ACCEPTED)
def start_autonomous_triage(
    files: list[UploadFile] | None = File(default=None),
    text: str | None = Form(default=None),
    url: str | None = Form(default=None),
    case_id: str | None = Form(default=None),
    auto_create_case: bool = Form(default=True),
    case_title: str | None = Form(default=None),
    trigger_source: str = Form(default="manual_triage"),
    run_async: bool = Form(default=True),
    use_ollama_brief: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Accept mixed artifacts (files, ZIP bundle, text, URL) and trigger autonomous triage."""
    linked_case = None
    if case_id:
        linked_case = get_accessible_case(db, case_id=case_id, user=current_user, write=True)
        if linked_case is None:
            raise HTTPException(status_code=404, detail="Specified investigation case was not found.")

    staged_files = _stage_uploads(files)
    submitted_urls = [u.strip() for u in (url or "").splitlines() if u.strip()]
    clean_text = text.strip() if text and text.strip() else None

    if not staged_files and not submitted_urls and not clean_text:
        raise HTTPException(
            status_code=400,
            detail="Provide at least one file, URL, or suspicious text message for autonomous triage.",
        )

    allowed_triggers = {"manual_triage", "zip_bundle", "watch_folder", "webhook", "chat_agent", "browser_extension", "demo_seed"}
    safe_trigger = trigger_source.strip().lower()
    if safe_trigger not in allowed_triggers:
        safe_trigger = "manual_triage"

    job = enqueue_triage_job(
        db,
        user=current_user,
        case=linked_case,
        trigger_source=safe_trigger,
        staged_files=staged_files,
        submitted_text=clean_text,
        submitted_urls=submitted_urls,
        auto_create_case=bool(auto_create_case),
        case_title=case_title,
        run_async=bool(run_async),
        use_ollama_brief=bool(use_ollama_brief),
    )
    return {"status": "accepted" if run_async else "completed", "job": serialize_automation_job(job)}


@router.get("/jobs")
def list_automation_jobs(
    limit: int = Query(default=25, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(AutomationJob)
        .filter(AutomationJob.owner_id == current_user.id)
        .order_by(AutomationJob.created_at.desc())
        .limit(limit)
        .all()
    )
    serialized = [serialize_automation_job(row) for row in rows]
    total_qrs = sum(int(((item.get("ioc_graph") or {}).get("summary") or {}).get("qr_count", 0)) for item in serialized)
    total_matches = sum(int(((item.get("ioc_graph") or {}).get("summary") or {}).get("cross_case_match_count", 0)) for item in serialized)
    high_priority = sum(1 for item in serialized if (item.get("playbook") or {}).get("priority_band") == "HIGH_PRIORITY_TRIAGE")
    return {
        "status": "success",
        "count": len(serialized),
        "telemetry": {
            "total_jobs": len(serialized),
            "completed_jobs": sum(1 for item in serialized if item["status"] == "COMPLETED"),
            "active_jobs": sum(1 for item in serialized if item["status"] in {"QUEUED", "RUNNING"}),
            "high_priority_jobs": high_priority,
            "total_qrs_decoded": total_qrs,
            "total_cross_case_phash_matches": total_matches,
        },
        "jobs": serialized,
    }


@router.get("/jobs/{job_id}")
def get_automation_job(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    job = _accessible_job(db, job_id, current_user)
    return {"status": "success", "job": serialize_automation_job(job)}


@router.get("/jobs/{job_id}/stream")
async def stream_automation_job(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Stream live stage progress via Server-Sent Events until the triage run completes."""
    _accessible_job(db, job_id, current_user)

    async def event_stream():
        last_sig = None
        for _ in range(180):
            with SessionLocal() as poll_db:
                row = poll_db.query(AutomationJob).filter(AutomationJob.id == job_id).first()
                if row is None:
                    yield f"event: error\ndata: {json.dumps({'detail': 'Automation job removed'})}\n\n"
                    return
                payload = serialize_automation_job(row)
            sig = (payload["status"], payload["progress_pct"], payload["current_stage"], len(payload["stages"]))
            if sig != last_sig:
                last_sig = sig
                yield f"event: progress\ndata: {json.dumps(payload, default=str)}\n\n"
            if payload["status"] in {"COMPLETED", "FAILED"}:
                yield f"event: done\ndata: {json.dumps(payload, default=str)}\n\n"
                return
            await asyncio.sleep(0.4)
        yield f"event: timeout\ndata: {json.dumps({'job_id': job_id})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.post("/watch/scan")
def scan_watch_inbox(
    run_async: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Scan database/watch_inbox/ for dropped files and launch autonomous triage."""
    WATCH_INBOX_DIR.mkdir(parents=True, exist_ok=True)
    WATCH_PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    candidates = [
        path for path in WATCH_INBOX_DIR.iterdir()
        if path.is_file() and not path.name.startswith(".") and path.stat().st_size > 0
    ][:MAX_BATCH_FILES]

    if not candidates:
        return {
            "status": "empty",
            "watch_inbox_folder": "database/watch_inbox",
            "ingested_count": 0,
            "message": "No new files found in database/watch_inbox/.",
        }

    stage_dir = Path(tempfile.mkdtemp(prefix="dg-stage-"))
    staged: list[dict[str, str]] = []
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for path in candidates:
        clean = safe_filename(path.name)
        staged_path = stage_dir / f"{uuid.uuid4().hex[:8]}_{clean}"
        shutil.copyfile(path, staged_path)
        shutil.move(str(path), str(WATCH_PROCESSED_DIR / f"{stamp}_{clean}"))
        staged.append({"filename": clean, "path": str(staged_path)})

    job = enqueue_triage_job(
        db,
        user=current_user,
        case=None,
        trigger_source="watch_folder",
        staged_files=staged,
        submitted_text=None,
        submitted_urls=[],
        auto_create_case=True,
        case_title=f"Watch-Inbox Auto Ingestion ({len(staged)} artifact(s))",
        run_async=run_async,
    )
    return {
        "status": "ingested",
        "watch_inbox_folder": "database/watch_inbox",
        "ingested_count": len(staged),
        "job": serialize_automation_job(job),
    }


def _build_demo_qr_phishing_image(output_path: Path) -> None:
    """Create a synthetic QR-phishing ('quishing') banner PNG for live competition demos."""
    canvas = Image.new("RGB", (540, 540), color=(248, 250, 252))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((20, 20, 520, 96), fill=(16, 25, 34))
    draw.text((40, 46), "SYNTHETIC DEMO: ACCOUNT VERIFICATION NOTICE", fill=(255, 255, 255))
    draw.rectangle((140, 130, 400, 390), outline=(30, 41, 59), width=3)

    # Encode a real deterministic QR matrix using OpenCV's built-in QRCodeEncoder if available,
    # or draw a clean high-contrast QR payload if QRCodeEncoder isn't exposed.
    payload = "https://paypa1-verify-secure.xyz/login?redirect=http://verify-account.tk"
    qr_inserted = False
    if hasattr(cv2, "QRCodeEncoder"):
        try:
            encoder = cv2.QRCodeEncoder.create()
            qr_mat = encoder.encode(payload)
            if qr_mat is not None and qr_mat.size > 0:
                qr_pil = Image.fromarray(qr_mat).convert("RGB").resize((240, 240), Image.Resampling.NEAREST)
                canvas.paste(qr_pil, (150, 140))
                qr_inserted = True
        except Exception:
            qr_inserted = False

    if not qr_inserted:
        # Fallback: generate a simple finder-pattern graphic so image forensics still runs cleanly.
        draw.rectangle((165, 155, 235, 225), fill=(15, 23, 42))
        draw.rectangle((178, 168, 222, 212), fill=(248, 250, 252))
        draw.rectangle((190, 180, 210, 200), fill=(15, 23, 42))

    # Add a deliberate high-contrast splice patch in the corner to demonstrate ELA/noise artifacts.
    draw.rectangle((390, 430, 510, 510), fill=(220, 38, 38))
    draw.text((40, 430), "Urgent KYC / Account Check Demo", fill=(15, 23, 42))
    canvas.save(output_path, format="PNG")


@router.post("/demo/seed", status_code=status.HTTP_201_CREATED)
def run_competition_demo_seed(
    run_async: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create and execute a live multi-artifact synthetic phishing + media demo triage run."""
    stage_dir = Path(tempfile.mkdtemp(prefix="dg-stage-"))
    demo_image = stage_dir / "synthetic_quishing_notice.png"
    _build_demo_qr_phishing_image(demo_image)

    demo_text = (
        "URGENT SECURITY ALERT: Your PayPal & bank KYC will be suspended today. "
        "Verify immediately and enter your OTP at https://paypa1-verify-secure.xyz/login "
        "or scan the attached QR code. Helpline: +91-9800012345"
    )
    demo_urls = ["https://paypa1-verify-secure.xyz/login?redirect=http://verify-account.tk"]

    job = enqueue_triage_job(
        db,
        user=current_user,
        case=None,
        trigger_source="demo_seed",
        staged_files=[{"filename": "synthetic_quishing_notice.png", "path": str(demo_image)}],
        submitted_text=demo_text,
        submitted_urls=demo_urls,
        auto_create_case=True,
        case_title="Live Demo: Quishing + Brand Spoofing + Media Forensics",
        run_async=run_async,
    )
    return {"status": "success", "job": serialize_automation_job(job)}


@router.get("/graph/case/{case_id}")
def get_case_knowledge_graph(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Build an IOC & cross-modal evidence knowledge graph from a case's stored records."""
    case = get_accessible_case(db, case_id=case_id, user=current_user)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found.")

    evidences = db.query(Evidence).filter(Evidence.case_id == case.id).all()
    analyses = db.query(Analysis).filter(Analysis.case_id == case.id).all()
    analysis_by_id = {row.id: row for row in analyses}

    modality_runs: list[dict[str, Any]] = []
    urls: list[str] = []
    qr_findings: list[dict[str, Any]] = []
    phash_matches: list[dict[str, Any]] = []
    text_chunks: list[str] = []

    for ev in evidences:
        analysis = analysis_by_id.get(ev.analysis_id) if ev.analysis_id else None
        report = _json_loads(analysis.result_json if analysis else None, {})
        qr_codes = ((report.get("qr_scan") or {}).get("qr_codes") or []) if isinstance(report, dict) else []
        qr_findings.extend(qr_codes)
        for q in qr_codes:
            urls.extend(q.get("urls", []))
        if ev.modality == "URL" and ev.reference_value:
            urls.append(ev.reference_value)
        if isinstance(report, dict):
            if report.get("ocr_text"):
                text_chunks.append(str(report["ocr_text"]))
            if report.get("source_text_preview"):
                text_chunks.append(str(report["source_text_preview"]))
            phash_matches.extend(report.get("cross_case_phash_matches") or [])

        modality_runs.append({
            "modality": ev.modality,
            "evidence_id": ev.evidence_id,
            "analysis_id": ev.analysis_id,
            "filename": ev.original_filename,
            "sha256": ev.sha256,
            "prediction": analysis.prediction if analysis else None,
            "risk_level": analysis.risk_level if analysis else "INFO",
            "qr_codes": qr_codes,
        })

    threat_intel = analyze_threat_intelligence(
        urls=list(dict.fromkeys(urls)),
        text="\n".join(text_chunks),
        qr_codes=qr_findings,
    )
    graph = build_case_ioc_graph(
        case=case,
        modality_runs=modality_runs,
        threat_intel=threat_intel,
        qr_findings=qr_findings,
        phash_matches=phash_matches,
    )
    graph["threat_intelligence"] = threat_intel
    return {"status": "success", "case_id": case.id, "case_number": case.case_number, "graph": graph}


@router.get("/lab/benchmark")
def get_explainability_and_benchmark_lab(current_user: User = Depends(get_current_user)):
    """Return real recorded model metrics, calibration status, and forensic explainability guides."""
    image_history_path = BASE_DIR / "ai_engine" / "models" / "deepfake_training_history.json"
    audio_metrics_path = BASE_DIR / "ai_engine" / "audio" / "models" / "audio_classifier_metrics.json"

    image_metrics = _json_loads(image_history_path.read_text(encoding="utf-8"), {}) if image_history_path.is_file() else {}
    audio_metrics = _json_loads(audio_metrics_path.read_text(encoding="utf-8"), {}) if audio_metrics_path.is_file() else {}

    classifier = _get_classifier()
    image_calibration = (
        classifier.calibration_status()
        if classifier.model_status == "READY"
        else {"status": "NOT_CONFIGURED", "calibrated_probability_available": False}
    )

    return {
        "status": "success",
        "scientific_stance": (
            "DeepGuard AI reports recorded prototype evaluation metrics verbatim without inflation. "
            "Uncalibrated neural/tree scores are treated as forensic decision-support signals, never standalone proof."
        ),
        "image_model": {
            "architecture": image_metrics.get("model", "ResNet18"),
            "dataset": image_metrics.get("dataset", "Recorded local prototype split"),
            "splits": {
                "train": image_metrics.get("train_images"),
                "validation": image_metrics.get("validation_images"),
                "test": image_metrics.get("test_images"),
            },
            "test_results": image_metrics.get("test_results", {}),
            "epoch_history": [
                {
                    "phase": item.get("phase"),
                    "epoch": item.get("epoch"),
                    "train_accuracy": item.get("train_accuracy"),
                    "val_accuracy": (item.get("validation") or {}).get("accuracy"),
                    "val_f1_fake": (item.get("validation") or {}).get("f1_fake"),
                }
                for item in (image_metrics.get("history") or [])
            ],
            "calibration": image_calibration,
            "limitations": [
                "Small 30-image test split with recognized cross-split source-ID overlap.",
                "Recorded ROC-AUC 0.453 and fake recall 0.40 do not support standalone operational decisions.",
            ],
        },
        "audio_model": {
            "architecture": audio_metrics.get("model", "RandomForestClassifier"),
            "feature_dimension": audio_metrics.get("feature_dimension", 90),
            "splits": {
                "train": audio_metrics.get("train_samples"),
                "validation": audio_metrics.get("validation_samples"),
                "test": audio_metrics.get("test_samples"),
            },
            "test_accuracy": audio_metrics.get("test_accuracy"),
            "validation_accuracy": audio_metrics.get("validation_accuracy"),
            "confusion_matrix": audio_metrics.get("confusion_matrix"),
            "model_available": AUDIO_MODEL_PATH.is_file(),
            "limitations": audio_metrics.get("limitations", []),
        },
        "forensic_layers": [
            {
                "name": "Error Level Analysis (ELA)",
                "modality": "IMAGE",
                "purpose": "Highlights JPEG re-compression discrepancies around spliced or edited regions.",
            },
            {
                "name": "Grad-CAM Saliency",
                "modality": "IMAGE",
                "purpose": "Visualizes spatial CNN activations contributing to the ResNet-18 logit (saliency aid, not causal proof).",
            },
            {
                "name": "64-bit Perceptual dHash & aHash",
                "modality": "IMAGE",
                "purpose": "Links visually similar or re-encoded media across separate cases via Hamming distance <= 10.",
            },
            {
                "name": "QR-Phishing & Offline Threat Intel",
                "modality": "IMAGE / URL / TEXT",
                "purpose": "Decodes embedded QR payloads and detects Punycode/IDN homographs, brand typosquatting, and MITRE ATT&CK patterns.",
            },
            {
                "name": "C2PA Content Credentials & EXIF",
                "modality": "PROVENANCE",
                "purpose": "Inspects cryptographic provenance manifests when c2patool is available alongside EXIF software tags.",
            },
        ],
    }
