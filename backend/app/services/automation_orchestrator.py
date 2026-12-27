"""Autonomous multi-agent forensic triage, IOC graph, and SOAR playbook orchestrator."""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from PIL import Image
from sqlalchemy.orm import Session

from ai_engine.apk.detector import analyze_apk
from ai_engine.audio.classifier import classify_audio
from ai_engine.audio.feature_extractor import extract_audio_features
from ai_engine.audio.visualization import generate_audio_visualizations
from ai_engine.evidence_fusion import build_evidence_fusion
from ai_engine.fusion import fuse_results
from ai_engine.image.forensic_visuals import generate_forensic_visuals
from ai_engine.image.image_forensics import run_image_forensics
from ai_engine.models.deepfake_classifier import run_deepfake_classification
from ai_engine.models.gradcam import run_gradcam
from ai_engine.ocr.qr_detector import scan_qr_codes
from ai_engine.provenance.analyzer import analyze_provenance
from ai_engine.text.entity_extraction import extract_entities
from ai_engine.text.ocr import OCREngineUnavailable, extract_text_from_image
from ai_engine.text.risk_engine import assess_text_risk
from ai_engine.url.detector import analyze_url
from ai_engine.video.detector import run_video_detection
from backend.app.api.cases import CaseNumber
from backend.app.database.database import SessionLocal
from backend.app.database.models import Analysis, AutomationJob, Case, Evidence, User, utc_now
from backend.app.services.case_access import case_access_clause, get_accessible_case
from backend.app.services.chat_config import get_chat_settings
from backend.app.services.evidence_service import (
    EVIDENCE_VAULT,
    acquire_file_evidence,
    acquire_reference_evidence,
    append_custody_event,
    complete_evidence_analysis,
    detect_mime_type,
    mark_evidence_analysis_failed,
    private_path,
    safe_filename,
)
from forensics.hashing.perceptual_hash import compute_perceptual_hashes, hamming_distance, similarity_score
from threat_intelligence.threat_engine import analyze_threat_intelligence


logger = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parents[3]
STORAGE_DIR = BASE_DIR / "storage"
WATCH_INBOX_DIR = BASE_DIR / "database" / "watch_inbox"
WATCH_PROCESSED_DIR = WATCH_INBOX_DIR / "processed"

MAX_ZIP_ENTRIES = 12
MAX_ZIP_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
PHASH_MATCH_MAX_DISTANCE = 10

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}
VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".flac", ".ogg"}

_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="deepguard-auto")


def _utc_iso(value: datetime | None = None) -> str:
    stamp = value or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _json_loads(raw: str | None, fallback: Any) -> Any:
    try:
        return json.loads(raw) if raw else fallback
    except (json.JSONDecodeError, TypeError):
        return fallback


def serialize_automation_job(job: AutomationJob) -> dict[str, Any]:
    return {
        "job_id": job.id,
        "owner_id": job.owner_id,
        "case_id": job.case_id,
        "trigger_source": job.trigger_source,
        "status": job.status,
        "current_stage": job.current_stage,
        "progress_pct": job.progress_pct,
        "input_summary": _json_loads(job.input_summary_json, {}),
        "stages": _json_loads(job.stages_json, []),
        "ioc_graph": _json_loads(job.ioc_graph_json, {}),
        "playbook": _json_loads(job.playbook_json, {}),
        "brief_markdown": job.brief_markdown or "",
        "error_message": job.error_message,
        "created_at": _utc_iso(job.created_at),
        "started_at": _utc_iso(job.started_at) if job.started_at else None,
        "completed_at": _utc_iso(job.completed_at) if job.completed_at else None,
    }


def _classify_file_modality(path: Path) -> str:
    mime = detect_mime_type(path, path.name) or ""
    suffix = path.suffix.lower()
    if mime.startswith("image/") or suffix in IMAGE_EXTENSIONS:
        return "IMAGE"
    if mime.startswith("video/") or suffix in VIDEO_EXTENSIONS:
        return "VIDEO"
    if mime.startswith("audio/") or suffix in AUDIO_EXTENSIONS:
        return "AUDIO"
    if suffix == ".apk" or mime == "application/vnd.android.package-archive":
        return "APK"
    if suffix in {".txt", ".log", ".eml", ".csv", ".json"}:
        return "TEXT_DOCUMENT"
    return "UNKNOWN"


def _extract_zip_safely(zip_path: Path, dest_dir: Path) -> list[Path]:
    extracted: list[Path] = []
    total_size = 0
    with zipfile.ZipFile(zip_path, "r") as archive:
        members = [info for info in archive.infolist() if not info.is_dir()]
        if len(members) > MAX_ZIP_ENTRIES:
            raise ValueError(f"Archive contains more than {MAX_ZIP_ENTRIES} files.")
        for info in members:
            total_size += max(0, int(info.file_size))
            if total_size > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise ValueError("Archive uncompressed payload exceeds the 50 MB automation limit.")
            clean_name = safe_filename(Path(info.filename).name)
            if not clean_name:
                continue
            target = (dest_dir / f"{uuid.uuid4().hex[:8]}_{clean_name}").resolve()
            if dest_dir.resolve() not in target.parents:
                continue
            with archive.open(info, "r") as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)
            if target.stat().st_size > 0:
                extracted.append(target)
    return extracted


def _find_cross_case_phash_matches(
    db: Session,
    *,
    user: User,
    current_evidence_id: str,
    dhash: str | None,
) -> list[dict[str, Any]]:
    if not dhash:
        return []
    accessible_case_ids = {
        row.id for row in db.query(Case.id).filter(case_access_clause(user)).all()
    }
    candidates = (
        db.query(Evidence)
        .filter(Evidence.modality == "IMAGE", Evidence.evidence_id != current_evidence_id)
        .order_by(Evidence.acquired_at.desc())
        .limit(120)
        .all()
    )
    matches: list[dict[str, Any]] = []
    for row in candidates:
        if row.case_id and row.case_id not in accessible_case_ids:
            continue
        if not row.case_id and row.uploader_id != user.id:
            continue
        other_dhash = None
        if row.analysis_id:
            analysis = db.query(Analysis).filter(Analysis.id == row.analysis_id).first()
            parsed = _json_loads(analysis.result_json if analysis else None, {})
            other_dhash = ((parsed.get("perceptual_hashes") or {}).get("dhash")) if isinstance(parsed, dict) else None
        if not other_dhash and row.working_relative_path:
            try:
                working = private_path(row.working_relative_path)
                if working.is_file():
                    other_dhash = compute_perceptual_hashes(working).get("dhash")
            except Exception:
                other_dhash = None
        if not other_dhash:
            continue
        dist = hamming_distance(dhash, other_dhash)
        if dist <= PHASH_MATCH_MAX_DISTANCE:
            matches.append({
                "matched_evidence_id": row.evidence_id,
                "matched_case_id": row.case_id,
                "matched_filename": row.original_filename,
                "hamming_distance": dist,
                "similarity": similarity_score(dhash, other_dhash),
                "exact_sha256_match": False,
            })
    matches.sort(key=lambda item: item["hamming_distance"])
    return matches[:8]


def _run_image_bundle(
    db: Session,
    *,
    user: User,
    case: Case | None,
    file_path: Path,
    filename: str,
) -> tuple[dict[str, Any], list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    """Run image forensics + deepfake classifier + Grad-CAM + provenance + QR + OCR + pHash."""
    evidence = acquire_file_evidence(
        db,
        user=user,
        case=case,
        modality="IMAGE",
        filename=filename,
        mime_type=detect_mime_type(file_path, filename),
        source_path=file_path,
        acquisition_metadata={"source": "autonomous_triage"},
    )
    working = private_path(evidence.working_relative_path)
    sha256 = evidence.sha256

    try:
        with Image.open(working) as img:
            basic_metadata = {"width": img.size[0], "height": img.size[1], "format": img.format, "mode": img.mode}
        forensic_results = run_image_forensics(working)
        forensics_dir = STORAGE_DIR / "forensics" / sha256
        forensics_dir.mkdir(parents=True, exist_ok=True)
        visuals_raw = generate_forensic_visuals(working, forensics_dir)
        visual_artifacts = {}
        for key, path_str in visuals_raw.items():
            try:
                rel = Path(path_str).resolve().relative_to(BASE_DIR.resolve()).as_posix()
                visual_artifacts[key] = rel
            except ValueError:
                visual_artifacts[key] = str(path_str)

        deepfake_results = run_deepfake_classification(working)
        gradcam_dir = forensics_dir / "gradcam.jpg"
        gradcam_results = run_gradcam(working, gradcam_dir)
        if gradcam_dir.is_file():
            visual_artifacts["gradcam"] = gradcam_dir.relative_to(BASE_DIR).as_posix()

        provenance_report = analyze_provenance(working)
        qr_scan = scan_qr_codes(working)
        phash_result = compute_perceptual_hashes(working)
        phash_matches = _find_cross_case_phash_matches(
            db, user=user, current_evidence_id=evidence.evidence_id, dhash=phash_result.get("dhash")
        )

        ocr_text = ""
        ocr_status = "UNAVAILABLE"
        try:
            ocr_res = extract_text_from_image(working)
            ocr_text = ocr_res.get("text", "") or ""
            ocr_status = ocr_res.get("status", "OCR_COMPLETED")
        except OCREngineUnavailable:
            ocr_status = "TESSERACT_NOT_INSTALLED"
        except Exception:
            ocr_status = "OCR_FAILED"

        discovered_urls: list[str] = list(qr_scan.get("extracted_urls", []))
        ocr_entities = extract_entities(ocr_text) if ocr_text else {}
        for url in ocr_entities.get("urls", []) + ocr_entities.get("ocr_recovered_urls", []):
            if url not in discovered_urls:
                discovered_urls.append(url)

        evidence_fusion = build_evidence_fusion(
            deepfake_results=deepfake_results,
            forensic_results=forensic_results,
            face_results={},
            geometry_results={},
            symmetry_results={},
            displacement_results={},
            texture_results={},
            artifact_results={},
        )

        report = {
            "project": "DeepGuard AI",
            "analysis_version": "10.0-autonomous",
            "filename": filename,
            "sha256": sha256,
            "metadata": basic_metadata,
            "forensics": forensic_results,
            "deepfake_classification": deepfake_results,
            "explainable_ai": {"method": "Grad-CAM", "results": gradcam_results},
            "evidence_fusion": evidence_fusion,
            "provenance": provenance_report,
            "qr_scan": qr_scan,
            "ocr_status": ocr_status,
            "ocr_text": ocr_text[:2000],
            "ocr_entities": ocr_entities,
            "perceptual_hashes": phash_result,
            "cross_case_phash_matches": phash_matches,
            "visual_artifacts": visual_artifacts,
            "risk": {
                "risk_score": None,
                "risk_level": "NOT_CALIBRATED",
                "raw_model_score": deepfake_results.get("fake_probability"),
                "calibrated_probability": None,
                "calibration_status": "NOT_CONFIGURED",
            },
        }
        analysis = Analysis(
            case_id=case.id if case else None,
            analysis_type="IMAGE",
            filename=filename,
            sha256=sha256,
            prediction=deepfake_results.get("prediction"),
            risk_score=None,
            risk_level="NOT_CALIBRATED" if deepfake_results.get("fake_probability") is not None else "PENDING",
            result_json=json.dumps(report, default=str),
        )
        normalized = complete_evidence_analysis(db, evidence=evidence, analysis=analysis, user=user, report=report)
        summary = {
            "modality": "IMAGE",
            "evidence_id": evidence.evidence_id,
            "analysis_id": analysis.id,
            "filename": filename,
            "sha256": sha256,
            "prediction": analysis.prediction,
            "raw_fake_probability": deepfake_results.get("fake_probability"),
            "qr_count": qr_scan.get("qr_count", 0),
            "qr_codes": qr_scan.get("qr_codes", []),
            "perceptual_hashes": phash_result,
            "cross_case_match_count": len(phash_matches),
            "visual_artifacts": visual_artifacts,
            "normalized": normalized,
            "report": report,
        }
        return summary, discovered_urls, qr_scan.get("qr_codes", []), phash_matches
    except Exception as exc:
        mark_evidence_analysis_failed(db, evidence=evidence, user=user, error=exc)
        raise


def _run_audio_bundle(db: Session, *, user: User, case: Case | None, file_path: Path, filename: str) -> dict[str, Any]:
    evidence = acquire_file_evidence(
        db,
        user=user,
        case=case,
        modality="AUDIO",
        filename=filename,
        mime_type=detect_mime_type(file_path, filename),
        source_path=file_path,
        acquisition_metadata={"source": "autonomous_triage"},
    )
    working = private_path(evidence.working_relative_path)
    try:
        features = extract_audio_features(working)
        classification = classify_audio(working)
        vis_dir = STORAGE_DIR / "audio_forensics" / evidence.sha256
        vis_dir.mkdir(parents=True, exist_ok=True)
        visuals = generate_audio_visualizations(working, vis_dir)
        report = {
            "status": "AUDIO_ANALYSIS_COMPLETED",
            "filename": filename,
            "sha256": evidence.sha256,
            "features": features,
            "classification": classification,
            "visual_artifacts": visuals,
        }
        analysis = Analysis(
            case_id=case.id if case else None,
            analysis_type="AUDIO",
            filename=filename,
            sha256=evidence.sha256,
            prediction=classification.get("prediction"),
            risk_score=None,
            risk_level="NOT_CALIBRATED",
            result_json=json.dumps(report, default=str),
        )
        normalized = complete_evidence_analysis(db, evidence=evidence, analysis=analysis, user=user, report=report)
        return {
            "modality": "AUDIO",
            "evidence_id": evidence.evidence_id,
            "analysis_id": analysis.id,
            "filename": filename,
            "sha256": evidence.sha256,
            "prediction": analysis.prediction,
            "raw_fake_probability": classification.get("fake_probability"),
            "normalized": normalized,
            "report": report,
        }
    except Exception as exc:
        mark_evidence_analysis_failed(db, evidence=evidence, user=user, error=exc)
        raise


def _run_video_bundle(db: Session, *, user: User, case: Case | None, file_path: Path, filename: str) -> dict[str, Any]:
    evidence = acquire_file_evidence(
        db,
        user=user,
        case=case,
        modality="VIDEO",
        filename=filename,
        mime_type=detect_mime_type(file_path, filename),
        source_path=file_path,
        acquisition_metadata={"source": "autonomous_triage"},
    )
    working = private_path(evidence.working_relative_path)
    try:
        vis_dir = STORAGE_DIR / "video_forensics" / evidence.sha256
        vis_dir.mkdir(parents=True, exist_ok=True)
        report = run_video_detection(working, output_dir=vis_dir)
        analysis = Analysis(
            case_id=case.id if case else None,
            analysis_type="VIDEO",
            filename=filename,
            sha256=evidence.sha256,
            prediction=report.get("prediction"),
            risk_score=None,
            risk_level="NOT_CALIBRATED",
            result_json=json.dumps(report, default=str),
        )
        normalized = complete_evidence_analysis(db, evidence=evidence, analysis=analysis, user=user, report=report)
        return {
            "modality": "VIDEO",
            "evidence_id": evidence.evidence_id,
            "analysis_id": analysis.id,
            "filename": filename,
            "sha256": evidence.sha256,
            "prediction": analysis.prediction,
            "normalized": normalized,
            "report": report,
        }
    except Exception as exc:
        mark_evidence_analysis_failed(db, evidence=evidence, user=user, error=exc)
        raise


def _run_apk_bundle(db: Session, *, user: User, case: Case | None, file_path: Path, filename: str) -> dict[str, Any]:
    evidence = acquire_file_evidence(
        db,
        user=user,
        case=case,
        modality="APK",
        filename=filename,
        mime_type=detect_mime_type(file_path, filename),
        source_path=file_path,
        acquisition_metadata={"source": "autonomous_triage", "analysis_mode": "STATIC_ONLY"},
    )
    working = private_path(evidence.working_relative_path)
    try:
        report = analyze_apk(working)
        risk = report.get("risk") or {}
        analysis = Analysis(
            case_id=case.id if case else None,
            analysis_type="APK",
            filename=filename,
            sha256=evidence.sha256,
            prediction=risk.get("prediction"),
            risk_score=float(risk["score"]) if risk.get("score") is not None else None,
            risk_level=risk.get("risk_level"),
            result_json=json.dumps(report, default=str),
        )
        normalized = complete_evidence_analysis(db, evidence=evidence, analysis=analysis, user=user, report=report)
        return {
            "modality": "APK",
            "evidence_id": evidence.evidence_id,
            "analysis_id": analysis.id,
            "filename": filename,
            "sha256": evidence.sha256,
            "prediction": analysis.prediction,
            "risk_score": analysis.risk_score,
            "risk_level": analysis.risk_level,
            "normalized": normalized,
            "report": report,
        }
    except Exception as exc:
        mark_evidence_analysis_failed(db, evidence=evidence, user=user, error=exc)
        raise


def _run_url_item(db: Session, *, user: User, case: Case | None, url: str) -> dict[str, Any]:
    evidence = acquire_reference_evidence(
        db,
        user=user,
        case=case,
        modality="URL",
        reference=url,
        acquisition_metadata={"source": "autonomous_triage", "network_fetch_performed": False},
    )
    try:
        result = analyze_url(url)
        classification = result.get("ai_classification") or {}
        risk_score = classification.get("risk_score", result.get("risk_score"))
        risk_level = str(classification.get("risk_level") or "LOW").upper()
        prediction = classification.get("prediction")
        analysis = Analysis(
            case_id=case.id if case else None,
            analysis_type="URL",
            filename=url,
            sha256=None,
            prediction=prediction,
            risk_score=float(risk_score) if risk_score is not None else None,
            risk_level=risk_level,
            result_json=json.dumps(result, default=str),
        )
        normalized = complete_evidence_analysis(db, evidence=evidence, analysis=analysis, user=user, report=result)
        return {
            "modality": "URL",
            "evidence_id": evidence.evidence_id,
            "analysis_id": analysis.id,
            "url": url,
            "sha256": evidence.sha256,
            "prediction": prediction,
            "risk_score": analysis.risk_score,
            "risk_level": risk_level,
            "normalized": normalized,
            "report": result,
        }
    except Exception as exc:
        mark_evidence_analysis_failed(db, evidence=evidence, user=user, error=exc)
        raise


def _run_text_item(db: Session, *, user: User, case: Case | None, text_content: str, label: str = "submitted_message.txt") -> tuple[dict[str, Any], list[str]]:
    evidence = acquire_reference_evidence(
        db,
        user=user,
        case=case,
        modality="TEXT",
        reference=text_content[:12000],
        acquisition_metadata={"source": "autonomous_triage", "label": label},
    )
    try:
        entities = extract_entities(text_content)
        risk_assessment = assess_text_risk(entities, text_content)
        report = {
            "status": "TEXT_ANALYSIS_COMPLETED",
            "source_text_preview": text_content[:1000],
            "entities": entities,
            "risk_assessment": risk_assessment,
        }
        analysis = Analysis(
            case_id=case.id if case else None,
            analysis_type="TEXT",
            filename=label,
            sha256=evidence.sha256,
            prediction=risk_assessment.get("prediction"),
            risk_score=risk_assessment.get("risk_score"),
            risk_level=risk_assessment.get("risk_level"),
            result_json=json.dumps(report, default=str),
        )
        normalized = complete_evidence_analysis(db, evidence=evidence, analysis=analysis, user=user, report=report)
        urls = list(dict.fromkeys(entities.get("urls", []) + entities.get("ocr_recovered_urls", [])))
        return {
            "modality": "TEXT",
            "evidence_id": evidence.evidence_id,
            "analysis_id": analysis.id,
            "filename": label,
            "sha256": evidence.sha256,
            "prediction": analysis.prediction,
            "risk_score": analysis.risk_score,
            "risk_level": analysis.risk_level,
            "entities": entities,
            "normalized": normalized,
            "report": report,
        }, urls
    except Exception as exc:
        mark_evidence_analysis_failed(db, evidence=evidence, user=user, error=exc)
        raise


def build_case_ioc_graph(
    *,
    case: Case | None,
    modality_runs: list[dict[str, Any]],
    threat_intel: dict[str, Any],
    qr_findings: list[dict[str, Any]],
    phash_matches: list[dict[str, Any]],
) -> dict[str, Any]:
    """Construct a structured node/edge Knowledge Graph of evidence, IOCs, brands, and MITRE techniques."""
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    def add_node(node_id: str, label: str, kind: str, severity: str = "INFO", meta: dict[str, Any] | None = None) -> None:
        if node_id not in nodes:
            nodes[node_id] = {
                "id": node_id,
                "label": label[:72],
                "kind": kind,
                "severity": severity,
                "meta": meta or {},
            }

    def add_edge(source: str, target: str, relation: str) -> None:
        key = (source, target, relation)
        if not any((e["source"], e["target"], e["relation"]) == key for e in edges):
            edges.append({"source": source, "target": target, "relation": relation})

    root_id = f"case:{case.id}" if case else "triage:session"
    add_node(
        root_id,
        case.case_number if case else "Triage Session",
        "CASE",
        "INFO",
        {"title": case.title if case else "Ad-hoc Autonomous Triage"},
    )

    for run in modality_runs:
        ev_id = run.get("evidence_id") or f"mod:{run.get('modality')}:{len(nodes)}"
        modality = run.get("modality", "UNKNOWN")
        sev = str(run.get("risk_level") or "INFO").upper()
        if sev not in {"CRITICAL", "HIGH", "MODERATE", "LOW", "NOT_CALIBRATED", "PENDING"}:
            sev = "INFO"
        add_node(
            ev_id,
            f"{modality}: {run.get('filename') or run.get('url') or ev_id}",
            f"EVIDENCE_{modality}",
            sev,
            {"sha256": run.get("sha256"), "prediction": run.get("prediction")},
        )
        add_edge(root_id, ev_id, "PRESERVED_EVIDENCE")

        for qr in run.get("qr_codes", []):
            payload = str(qr.get("payload", ""))
            qr_id = f"qr:{abs(hash(payload))}"
            add_node(qr_id, f"QR ({qr.get('payload_type')}): {payload[:42]}", "QR_PAYLOAD", str(qr.get("risk_hint", "MODERATE")))
            add_edge(ev_id, qr_id, "DECODED_QR")
            for url in qr.get("urls", []):
                url_id = f"url:{url}"
                add_node(url_id, url[:60], "URL", "HIGH")
                add_edge(qr_id, url_id, "REDIRECTS_TO")

    for url_item in threat_intel.get("url_assessments", []):
        url = url_item.get("url", "")
        host = url_item.get("hostname", "")
        score = float(url_item.get("heuristic_threat_score", 0.0))
        sev = "HIGH" if score >= 65 else ("MODERATE" if score >= 30 else "LOW")
        url_id = f"url:{url}"
        add_node(url_id, url[:60], "URL", sev, {"score": score})
        add_edge(root_id, url_id, "EXTRACTED_IOC")
        if host:
            dom_id = f"domain:{host}"
            add_node(dom_id, host, "DOMAIN", sev)
            add_edge(url_id, dom_id, "RESOLVES_HOST")
            for brand in url_item.get("brand_targets", []):
                brand_id = f"brand:{brand}"
                add_node(brand_id, f"Impersonated: {brand.upper()}", "SPOOFED_BRAND", "CRITICAL")
                add_edge(dom_id, brand_id, "IMPERSONATES_BRAND")

    for tech in threat_intel.get("mitre_attack_techniques", []):
        tech_id = f"mitre:{tech}"
        add_node(tech_id, f"MITRE {tech}", "MITRE_ATTACK", "HIGH")
        add_edge(root_id, tech_id, "MAPPED_TECHNIQUE")

    for match in phash_matches:
        match_id = f"match:{match['matched_evidence_id']}"
        add_node(
            match_id,
            f"Prior Case Match: {match['matched_filename']} ({int(match['similarity'] * 100)}%)",
            "CROSS_CASE_MATCH",
            "HIGH",
            match,
        )
        add_edge(root_id, match_id, "PERCEPTUAL_HASH_SIMILARITY")

    return {
        "nodes": list(nodes.values()),
        "edges": edges,
        "summary": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "qr_count": len(qr_findings),
            "cross_case_match_count": len(phash_matches),
            "mitre_count": len(threat_intel.get("mitre_attack_techniques", [])),
        },
    }


def _build_soar_playbook(
    *,
    modality_runs: list[dict[str, Any]],
    threat_intel: dict[str, Any],
    fusion: dict[str, Any],
    qr_findings: list[dict[str, Any]],
    phash_matches: list[dict[str, Any]],
) -> dict[str, Any]:
    """Generate a deterministic, honesty-preserving SOAR incident response playbook."""
    threat_score = float(threat_intel.get("heuristic_threat_score", 0.0))
    has_spoof = bool(threat_intel.get("spoofed_brands"))
    has_payment_qr = any(q.get("payload_type") in {"UPI_PAYMENT_INTENT", "CRYPTO_PAYMENT"} for q in qr_findings)
    has_apk_high = any(r.get("modality") == "APK" and str(r.get("risk_level")).upper() == "HIGH" for r in modality_runs)
    has_uncalibrated_synthetic_signal = any(
        r.get("modality") in {"IMAGE", "AUDIO"} and (r.get("raw_fake_probability") or 0.0) >= 0.65
        for r in modality_runs
    )

    if threat_score >= 65 or has_spoof or has_apk_high or (has_payment_qr and threat_score >= 30):
        priority_band = "HIGH_PRIORITY_TRIAGE"
    elif threat_score >= 30 or phash_matches or has_uncalibrated_synthetic_signal or qr_findings:
        priority_band = "MODERATE_INVESTIGATION"
    else:
        priority_band = "LOW_OR_BASELINE_REVIEW"

    actions: list[dict[str, Any]] = [
        {
            "step": 1,
            "action": "Evidence Preservation & Custody Checkpoint",
            "status": "AUTOMATED_COMPLETE",
            "detail": f"Preserved {len(modality_runs)} evidence item(s) with SHA-256 digests and hash-chained custody events.",
        }
    ]

    if qr_findings:
        actions.append({
            "step": len(actions) + 1,
            "action": "Quarantine QR-Encoded Destinations",
            "status": "RECOMMENDED_CONTAINMENT",
            "detail": f"Decoded {len(qr_findings)} QR payload(s). Block unverified QR payment/shortener redirects before user interaction.",
        })
    if has_spoof:
        actions.append({
            "step": len(actions) + 1,
            "action": "Domain & Brand Impersonation Takedown Prep",
            "status": "RECOMMENDED_CONTAINMENT",
            "detail": f"Detected lookalike brand targeting ({', '.join(threat_intel['spoofed_brands'])}). Preserve URL IOC and submit registrar/abuse escalation after analyst confirmation.",
        })
    if phash_matches:
        actions.append({
            "step": len(actions) + 1,
            "action": "Cross-Case Campaign Clustering",
            "status": "AUTOMATED_CORRELATION",
            "detail": f"Matched perceptual dHash against {len(phash_matches)} prior evidence item(s). Link related cases for campaign attribution.",
        })
    if has_uncalibrated_synthetic_signal:
        actions.append({
            "step": len(actions) + 1,
            "action": "Human-in-the-Loop Synthetic Media Review",
            "status": "ANALYST_VERIFICATION_REQUIRED",
            "detail": "Prototype media model emitted an elevated raw synthetic score (uncalibrated). Inspect Grad-CAM, ELA, and provenance/C2PA metadata before making an attribution claim.",
        })
    if has_apk_high:
        actions.append({
            "step": len(actions) + 1,
            "action": "Android Package Containment",
            "status": "RECOMMENDED_CONTAINMENT",
            "detail": "Static APK inspection flagged high-risk permission/string indicators. Prevent installation and inspect signing certificate.",
        })
    actions.append({
        "step": len(actions) + 1,
        "action": "Export Hash-Verified Case Package",
        "status": "READY",
        "detail": "Generate versioned JSON/PDF forensic report and verifiable ZIP bundle from the Case Desk.",
    })

    return {
        "playbook_version": "1.0",
        "priority_band": priority_band,
        "automated_verdict": "INCONCLUSIVE_PENDING_ANALYST_REVIEW",
        "mitre_attack_techniques": threat_intel.get("mitre_attack_techniques", []),
        "fusion_assessment": fusion.get("assessment"),
        "actions": actions,
        "scientific_guardrail": (
            "Autonomous triage automates evidence preservation, IOC extraction, heuristic threat intel, and workflow routing. "
            "Uncalibrated ML scores remain decision aids and do not constitute legal proof."
        ),
    }


def _synthesize_brief(
    *,
    case: Case | None,
    modality_runs: list[dict[str, Any]],
    threat_intel: dict[str, Any],
    fusion: dict[str, Any],
    playbook: dict[str, Any],
    qr_findings: list[dict[str, Any]],
    phash_matches: list[dict[str, Any]],
    use_ollama: bool = False,
) -> str:
    lines = [
        f"## Autonomous Triage Brief — {case.case_number if case else 'Ad-hoc Session'}",
        f"- **Priority Band:** `{playbook['priority_band']}`",
        f"- **Automated Forensic Verdict:** `{playbook['automated_verdict']}`",
        f"- **Artifacts Analyzed:** {len(modality_runs)} ({', '.join(sorted({r['modality'] for r in modality_runs})) or 'None'})",
        f"- **Offline Threat Intel Tier:** `{threat_intel.get('threat_tier')}` (heuristic score `{threat_intel.get('heuristic_threat_score')}/100`, calibrated: `False`)",
    ]
    if threat_intel.get("spoofed_brands"):
        lines.append(f"- **Brand Impersonation Alerts:** {', '.join(threat_intel['spoofed_brands'])}")
    if qr_findings:
        lines.append(f"- **QR Codes Decoded:** {len(qr_findings)} payload(s) extracted")
    if phash_matches:
        lines.append(f"- **Cross-Case Perceptual Hash Matches:** {len(phash_matches)} visual match(es) detected")
    if threat_intel.get("mitre_attack_techniques"):
        lines.append(f"- **MITRE ATT&CK Mapping:** {', '.join(threat_intel['mitre_attack_techniques'])}")
    lines.append(f"- **Cross-Modal Fusion:** `{fusion.get('assessment')}` ({len(fusion.get('correlations', []))} shared observation correlation(s))")
    lines.append("\n### Recommended Examiner Actions")
    for act in playbook.get("actions", []):
        lines.append(f"{act['step']}. **{act['action']}** (`{act['status']}`) — {act['detail']}")

    deterministic_brief = "\n".join(lines)
    if not use_ollama:
        return deterministic_brief

    settings = get_chat_settings()
    if settings.provider != "ollama" or not settings.configured or not settings.base_url:
        return deterministic_brief

    try:
        prompt = (
            "Rewrite this structured forensic triage summary into a crisp 5-bullet executive briefing. "
            "Do not invent any IDs, scores, or claims; preserve that automated scores are uncalibrated and inconclusive:\n\n"
            + deterministic_brief
        )
        with httpx.Client(timeout=6.0) as client:
            resp = client.post(
                f"{settings.base_url.rstrip('/')}/api/chat",
                json={
                    "model": settings.model,
                    "stream": False,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            if resp.status_code == 200:
                ai_text = (resp.json().get("message") or {}).get("content", "").strip()
                if ai_text:
                    return ai_text + "\n\n---\n" + deterministic_brief
    except Exception:
        pass
    return deterministic_brief


def _update_job(
    db: Session,
    job: AutomationJob,
    *,
    status: str | None = None,
    stage: str | None = None,
    progress_pct: int | None = None,
    stages: list[dict[str, Any]] | None = None,
) -> None:
    if status is not None:
        job.status = status
    if stage is not None:
        job.current_stage = stage[:80]
    if progress_pct is not None:
        job.progress_pct = max(0, min(100, int(progress_pct)))
    if stages is not None:
        job.stages_json = json.dumps(stages, default=str)
    db.commit()


def execute_triage_job(
    job_id: str,
    *,
    staged_files: list[dict[str, str]],
    submitted_text: str | None,
    submitted_urls: list[str],
    auto_create_case: bool,
    case_title: str | None,
    use_ollama_brief: bool = False,
) -> None:
    """Execute the full autonomous triage pipeline inside a durable DB session."""
    db = SessionLocal()
    stages: list[dict[str, Any]] = []
    temp_dirs: list[Path] = []
    try:
        job = db.query(AutomationJob).filter(AutomationJob.id == job_id).first()
        if job is None:
            return
        user = db.query(User).filter(User.id == job.owner_id).first()
        if user is None:
            job.status = "FAILED"
            job.error_message = "Owner account is no longer available."
            db.commit()
            return

        job.started_at = utc_now()
        stages.append({"stage": "INTAKE_AND_MODALITY_CLASSIFICATION", "status": "RUNNING", "started_at": _utc_iso()})
        _update_job(db, job, status="RUNNING", stage="Stage 1/5: Intake & auto-classification", progress_pct=12, stages=stages)

        case = None
        if job.case_id:
            case = get_accessible_case(db, case_id=job.case_id, user=user, write=True)
        elif auto_create_case:
            case_number = f"DG-AUTO-{CaseNumber.next(db)}"
            case = Case(
                case_number=case_number,
                title=(case_title or f"Autonomous Triage {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")[:255],
                description="Automatically created by DeepGuard Autonomous AI Triage Orchestrator.",
                status="OPEN",
                priority="HIGH",
                owner_id=user.id,
            )
            db.add(case)
            db.commit()
            db.refresh(case)
            job.case_id = case.id
            append_custody_event(
                db,
                action="CASE_CREATED",
                actor=user,
                case=case,
                details={"case_number": case.case_number, "trigger": job.trigger_source, "automation_job_id": job.id},
            )

        # Expand archives and classify staged files.
        work_items: list[tuple[str, Path, str]] = []
        extra_text_chunks: list[str] = [submitted_text] if submitted_text and submitted_text.strip() else []
        for entry in staged_files:
            path = Path(entry["path"])
            name = safe_filename(entry["filename"])
            if not path.is_file():
                continue
            if path.suffix.lower() == ".zip":
                zip_dir = Path(tempfile.mkdtemp(prefix="dg-auto-zip-"))
                temp_dirs.append(zip_dir)
                for inner in _extract_zip_safely(path, zip_dir):
                    mod = _classify_file_modality(inner)
                    if mod == "TEXT_DOCUMENT":
                        extra_text_chunks.append(inner.read_text(encoding="utf-8", errors="replace")[:12000])
                    elif mod != "UNKNOWN":
                        work_items.append((mod, inner, inner.name))
            else:
                mod = _classify_file_modality(path)
                if mod == "TEXT_DOCUMENT":
                    extra_text_chunks.append(path.read_text(encoding="utf-8", errors="replace")[:12000])
                elif mod != "UNKNOWN":
                    work_items.append((mod, path, name))

        stages[-1]["status"] = "COMPLETED"
        stages[-1]["completed_at"] = _utc_iso()
        stages[-1]["detail"] = f"Classified {len(work_items)} binary artifact(s), {len(extra_text_chunks)} text block(s), {len(submitted_urls)} URL(s)."

        # Stage 2 & 3: Modality Analysis + QR/OCR/pHash Extraction
        stages.append({"stage": "MULTIMODAL_FORENSICS_AND_IOC_EXTRACTION", "status": "RUNNING", "started_at": _utc_iso()})
        _update_job(db, job, stage="Stage 2/5: Multimodal forensics, QR & pHash extraction", progress_pct=40, stages=stages)

        modality_runs: list[dict[str, Any]] = []
        discovered_urls: list[str] = list(dict.fromkeys(u.strip() for u in submitted_urls if u and u.strip()))
        all_qr_findings: list[dict[str, Any]] = []
        all_phash_matches: list[dict[str, Any]] = []
        combined_text = "\n\n".join(extra_text_chunks).strip()

        for mod, fpath, fname in work_items:
            if mod == "IMAGE":
                run, img_urls, qr_codes, phash_hits = _run_image_bundle(db, user=user, case=case, file_path=fpath, filename=fname)
                modality_runs.append(run)
                for u in img_urls:
                    if u not in discovered_urls:
                        discovered_urls.append(u)
                all_qr_findings.extend(qr_codes)
                all_phash_matches.extend(phash_hits)
                if run.get("report", {}).get("ocr_text"):
                    combined_text = f"{combined_text}\n{run['report']['ocr_text']}".strip()
            elif mod == "AUDIO":
                modality_runs.append(_run_audio_bundle(db, user=user, case=case, file_path=fpath, filename=fname))
            elif mod == "VIDEO":
                modality_runs.append(_run_video_bundle(db, user=user, case=case, file_path=fpath, filename=fname))
            elif mod == "APK":
                modality_runs.append(_run_apk_bundle(db, user=user, case=case, file_path=fpath, filename=fname))

        if combined_text:
            text_run, text_urls = _run_text_item(db, user=user, case=case, text_content=combined_text)
            modality_runs.append(text_run)
            for u in text_urls:
                if u not in discovered_urls:
                    discovered_urls.append(u)

        stages[-1]["status"] = "COMPLETED"
        stages[-1]["completed_at"] = _utc_iso()
        stages[-1]["detail"] = f"Completed {len(modality_runs)} modality run(s); discovered {len(discovered_urls)} URL(s) and {len(all_qr_findings)} QR code(s)."

        # Stage 3: Automated Sub-Triage of Discovered URLs + Threat Intelligence
        stages.append({"stage": "THREAT_INTELLIGENCE_AND_URL_SUBTRIAGE", "status": "RUNNING", "started_at": _utc_iso()})
        _update_job(db, job, stage="Stage 3/5: Threat intelligence & discovered URL analysis", progress_pct=68, stages=stages)

        for url in discovered_urls[:10]:
            try:
                modality_runs.append(_run_url_item(db, user=user, case=case, url=url))
            except Exception as exc:
                logger.warning("Skipping invalid extracted URL %s: %s", url, exc)

        threat_intel = analyze_threat_intelligence(
            urls=discovered_urls,
            text=combined_text,
            qr_codes=all_qr_findings,
        )
        stages[-1]["status"] = "COMPLETED"
        stages[-1]["completed_at"] = _utc_iso()
        stages[-1]["detail"] = f"Threat tier: {threat_intel['threat_tier']} ({threat_intel['urls_inspected']} URL(s) inspected)."

        # Stage 4: Cross-Modal Fusion & Knowledge Graph
        stages.append({"stage": "CROSS_MODAL_FUSION_AND_IOC_GRAPH", "status": "RUNNING", "started_at": _utc_iso()})
        _update_job(db, job, stage="Stage 4/5: Cross-modal fusion & IOC graph", progress_pct=84, stages=stages)

        fusion_inputs: dict[str, dict[str, Any]] = {}
        for run in modality_runs:
            key = run["modality"].lower()
            if key in {"image", "video", "audio", "url", "apk", "text", "provenance"} and key not in fusion_inputs:
                fusion_inputs[key] = {**run.get("report", {}), "forensic_result": run.get("normalized"), "evidence_id": run.get("evidence_id"), "sha256": run.get("sha256")}
        fusion = fuse_results(**fusion_inputs)
        ioc_graph = build_case_ioc_graph(
            case=case,
            modality_runs=modality_runs,
            threat_intel=threat_intel,
            qr_findings=all_qr_findings,
            phash_matches=all_phash_matches,
        )
        ioc_graph["threat_intelligence"] = threat_intel
        ioc_graph["fusion_assessment"] = fusion.get("assessment")
        ioc_graph["modality_runs"] = [
            {
                "modality": r.get("modality"),
                "evidence_id": r.get("evidence_id"),
                "analysis_id": r.get("analysis_id"),
                "filename": r.get("filename") or r.get("url"),
                "prediction": r.get("prediction"),
                "risk_score": r.get("risk_score"),
                "risk_level": r.get("risk_level"),
                "raw_fake_probability": r.get("raw_fake_probability"),
                "visual_artifacts": r.get("visual_artifacts", {}),
                "qr_count": r.get("qr_count", 0),
                "cross_case_match_count": r.get("cross_case_match_count", 0),
            }
            for r in modality_runs
        ]
        stages[-1]["status"] = "COMPLETED"
        stages[-1]["completed_at"] = _utc_iso()

        # Stage 5: SOAR Playbook & Executive Brief
        stages.append({"stage": "SOAR_PLAYBOOK_AND_EXECUTIVE_BRIEF", "status": "RUNNING", "started_at": _utc_iso()})
        _update_job(db, job, stage="Stage 5/5: SOAR playbook & executive brief", progress_pct=94, stages=stages)

        playbook = _build_soar_playbook(
            modality_runs=modality_runs,
            threat_intel=threat_intel,
            fusion=fusion,
            qr_findings=all_qr_findings,
            phash_matches=all_phash_matches,
        )
        brief_md = _synthesize_brief(
            case=case,
            modality_runs=modality_runs,
            threat_intel=threat_intel,
            fusion=fusion,
            playbook=playbook,
            qr_findings=all_qr_findings,
            phash_matches=all_phash_matches,
            use_ollama=use_ollama_brief,
        )

        if case is not None:
            append_custody_event(
                db,
                action="AUTONOMOUS_TRIAGE_COMPLETED",
                actor=user,
                case=case,
                details={
                    "automation_job_id": job.id,
                    "priority_band": playbook["priority_band"],
                    "threat_tier": threat_intel["threat_tier"],
                    "artifacts_analyzed": len(modality_runs),
                },
            )

        stages[-1]["status"] = "COMPLETED"
        stages[-1]["completed_at"] = _utc_iso()

        job.ioc_graph_json = json.dumps(ioc_graph, default=str)
        job.playbook_json = json.dumps(playbook, default=str)
        job.brief_markdown = brief_md
        job.completed_at = utc_now()
        _update_job(db, job, status="COMPLETED", stage="Autonomous triage completed", progress_pct=100, stages=stages)
    except Exception as exc:
        logger.exception("Autonomous triage job %s failed", job_id)
        try:
            job = db.query(AutomationJob).filter(AutomationJob.id == job_id).first()
            if job is not None:
                job.error_message = str(exc)[:1000]
                job.completed_at = utc_now()
                _update_job(db, job, status="FAILED", stage="Autonomous triage failed", progress_pct=100, stages=stages)
        except Exception:
            db.rollback()
    finally:
        for item in staged_files:
            p = Path(item["path"])
            try:
                p.unlink(missing_ok=True)
                if p.parent.name.startswith("dg-stage-"):
                    shutil.rmtree(p.parent, ignore_errors=True)
            except OSError:
                pass
        for td in temp_dirs:
            shutil.rmtree(td, ignore_errors=True)
        db.close()


def enqueue_triage_job(
    db: Session,
    *,
    user: User,
    case: Case | None,
    trigger_source: str,
    staged_files: list[dict[str, str]],
    submitted_text: str | None,
    submitted_urls: list[str],
    auto_create_case: bool = True,
    case_title: str | None = None,
    run_async: bool = True,
    use_ollama_brief: bool = False,
) -> AutomationJob:
    job = AutomationJob(
        owner_id=user.id,
        case_id=case.id if case else None,
        trigger_source=trigger_source,
        status="QUEUED",
        current_stage="Queued for autonomous triage",
        progress_pct=5,
        input_summary_json=json.dumps({
            "files": [entry["filename"] for entry in staged_files],
            "has_text": bool(submitted_text and submitted_text.strip()),
            "urls": submitted_urls,
        }),
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    if run_async:
        _EXECUTOR.submit(
            execute_triage_job,
            job.id,
            staged_files=staged_files,
            submitted_text=submitted_text,
            submitted_urls=submitted_urls,
            auto_create_case=auto_create_case,
            case_title=case_title,
            use_ollama_brief=use_ollama_brief,
        )
    else:
        execute_triage_job(
            job.id,
            staged_files=staged_files,
            submitted_text=submitted_text,
            submitted_urls=submitted_urls,
            auto_create_case=auto_create_case,
            case_title=case_title,
            use_ollama_brief=use_ollama_brief,
        )
        db.expire_all()
        job = db.query(AutomationJob).filter(AutomationJob.id == job.id).first() or job

    return job
