"""Evidence preservation and tamper-evident custody services.

The evidence vault is intentionally not served by FastAPI's public /storage
mount. Analysis is performed on a separate working copy; API access to originals
must go through an authenticated, case-authorized route.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.app.database.models import (
    Analysis,
    AuditLog,
    Case,
    ChainOfCustodyEvent,
    Evidence,
    User,
)


PROJECT_ROOT = Path(__file__).resolve().parents[3]
EVIDENCE_VAULT = PROJECT_ROOT / "database" / "evidence_vault"
ORIGINALS_DIR = EVIDENCE_VAULT / "originals"
WORKING_DIR = EVIDENCE_VAULT / "working"


def utc_iso(value: datetime | None = None) -> str:
    stamp = value or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def detect_mime_type(path: str | Path, filename: str | None = None) -> str | None:
    """Identify common submitted formats from their byte signatures."""
    source = Path(path)
    with source.open("rb") as handle:
        header = handle.read(16)
    suffix = Path(filename or source.name).suffix.lower()
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith(b"GIF87a") or header.startswith(b"GIF89a"):
        return "image/gif"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "image/webp"
    if header.startswith(b"BM"):
        return "image/bmp"
    if header.startswith((b"II*\x00", b"MM\x00*")):
        return "image/tiff"
    if header.startswith(b"RIFF") and header[8:12] == b"WAVE":
        return "audio/wav"
    if header.startswith(b"fLaC"):
        return "audio/flac"
    if header.startswith(b"OggS"):
        return "audio/ogg" if suffix in {".ogg", ".oga"} else "video/ogg"
    if header.startswith(b"ID3") or (len(header) > 1 and header[0] == 0xFF and header[1] & 0xE0 == 0xE0):
        return "audio/mpeg"
    if header.startswith(b"RIFF") and header[8:12] == b"AVI ":
        return "video/x-msvideo"
    if header.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm" if suffix == ".webm" else "video/x-matroska"
    if len(header) >= 8 and header[4:8] == b"ftyp":
        if suffix in {".m4a", ".m4b", ".m4p"}:
            return "audio/mp4"
        return "video/quicktime" if suffix == ".mov" else "video/mp4"
    if header.startswith(b"PK\x03\x04") and suffix == ".apk":
        return "application/vnd.android.package-archive"
    return None


def safe_filename(value: str | None) -> str:
    candidate = str(value or "evidence.bin").replace("\\", "/").split("/")[-1]
    candidate = "".join(char for char in candidate if char >= " " and char != "\x7f")
    candidate = candidate.strip(" .")
    if not candidate or candidate in {".", ".."}:
        return "evidence.bin"
    return candidate[:240]


def create_intake_path(filename: str | None) -> Path:
    """Create a one-use upload staging path inside the private vault."""
    directory = EVIDENCE_VAULT / "intake" / uuid.uuid4().hex
    directory.mkdir(parents=True, exist_ok=False)
    return directory / safe_filename(filename)


def remove_intake_file(path: str | Path) -> None:
    candidate = Path(path)
    try:
        candidate.unlink(missing_ok=True)
        candidate.parent.rmdir()
    except OSError:
        # A failed cleanup does not alter the preserved evidence record.
        pass


def _chain_key(case_id: str | None, evidence_id: str | None) -> str:
    return f"case:{case_id}" if case_id else f"evidence:{evidence_id}"


def _event_payload(
    *,
    event_id: str,
    chain_key: str,
    sequence_no: int,
    evidence_id: str | None,
    case_id: str | None,
    actor_user_id: str | None,
    action: str,
    timestamp: str,
    details: dict[str, Any],
    previous_event_hash: str | None,
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "chain_key": chain_key,
        "sequence_no": sequence_no,
        "evidence_id": evidence_id,
        "case_id": case_id,
        "actor_user_id": actor_user_id,
        "action": action,
        "timestamp": timestamp,
        "details": details,
        "previous_event_hash": previous_event_hash,
    }


def event_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _begin_serialized_custody_write(db: Session) -> None:
    """Lock SQLite before reading the next sequence number in a chain.

    Evidence views can request a case chain, evidence list, and many protected
    artifacts at once. A deferred SQLite transaction lets those requests read
    the same prior sequence number before inserting. BEGIN IMMEDIATE reserves
    the writer slot first, so each request observes the preceding committed
    event and the unique (chain_key, sequence_no) constraint remains stable.
    """
    connection = db.connection()
    if connection.dialect.name != "sqlite":
        return

    proxied_connection = connection.connection
    driver_connection = getattr(proxied_connection, "driver_connection", proxied_connection)
    if not driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN IMMEDIATE")


def append_custody_event(
    db: Session,
    *,
    action: str,
    actor: User | None,
    case: Case | None = None,
    evidence: Evidence | None = None,
    details: dict[str, Any] | None = None,
    commit: bool = True,
) -> ChainOfCustodyEvent:
    _begin_serialized_custody_write(db)
    case_id = case.id if case else (evidence.case_id if evidence else None)
    evidence_id = evidence.evidence_id if evidence else None
    key = _chain_key(case_id, evidence_id)
    previous = (
        db.query(ChainOfCustodyEvent)
        .filter(ChainOfCustodyEvent.chain_key == key)
        .order_by(desc(ChainOfCustodyEvent.sequence_no))
        .first()
    )
    sequence_no = previous.sequence_no + 1 if previous else 1
    previous_hash = previous.event_hash if previous else None
    event_id = str(uuid.uuid4())
    timestamp = utc_iso()
    clean_details = details or {}
    payload = _event_payload(
        event_id=event_id,
        chain_key=key,
        sequence_no=sequence_no,
        evidence_id=evidence_id,
        case_id=case_id,
        actor_user_id=actor.id if actor else None,
        action=action.strip().upper(),
        timestamp=timestamp,
        details=clean_details,
        previous_event_hash=previous_hash,
    )
    row = ChainOfCustodyEvent(
        event_id=event_id,
        chain_key=key,
        sequence_no=sequence_no,
        evidence_id=evidence_id,
        case_id=case_id,
        actor_user_id=actor.id if actor else None,
        action=action.strip().upper(),
        timestamp=datetime.fromisoformat(timestamp.replace("Z", "+00:00")),
        details_json=canonical_json(clean_details),
        previous_event_hash=previous_hash,
        event_hash=event_hash(payload),
    )
    db.add(row)
    if actor:
        db.add(AuditLog(
            user_id=actor.id,
            action=action.strip().upper(),
            resource_type="EVIDENCE" if evidence else "CASE",
            resource_id=evidence_id or case_id,
            details=canonical_json(clean_details),
        ))
    db.flush()
    if commit:
        db.commit()
        db.refresh(row)
    return row


def _append_initial_events(db: Session, evidence: Evidence, actor: User, case: Case | None) -> None:
    append_custody_event(
        db,
        action="EVIDENCE_UPLOADED",
        actor=actor,
        case=case,
        evidence=evidence,
        details={
            "modality": evidence.modality,
            "filename": evidence.original_filename,
            "size_bytes": evidence.size_bytes,
        },
        commit=False,
    )
    append_custody_event(
        db,
        action="SHA256_CALCULATED",
        actor=actor,
        case=case,
        evidence=evidence,
        details={"sha256": evidence.sha256, "status": "VERIFIED"},
        commit=False,
    )
    if evidence.modality == "URL":
        preservation_action = "URL_REFERENCE_RECORDED"
        preservation_details = {
            "reference_sha256": evidence.sha256,
            "hash_basis": "submitted URL string encoded as UTF-8",
            "network_fetch_performed": False,
        }
    else:
        preservation_action = "ORIGINAL_PRESERVED"
        preservation_details = {
            "original_relative_path": evidence.original_relative_path,
            "working_copy_relative_path": evidence.working_relative_path,
            "working_copy_sha256": evidence.sha256,
        }
    append_custody_event(
        db,
        action=preservation_action,
        actor=actor,
        case=case,
        evidence=evidence,
        details=preservation_details,
        commit=False,
    )
    append_custody_event(
        db,
        action="ANALYSIS_STARTED",
        actor=actor,
        case=case,
        evidence=evidence,
        details={"modality": evidence.modality},
        commit=False,
    )
    db.commit()


def acquire_file_evidence(
    db: Session,
    *,
    user: User,
    case: Case | None,
    modality: str,
    filename: str | None,
    mime_type: str | None,
    source_path: str | Path,
    acquisition_metadata: dict[str, Any] | None = None,
) -> Evidence:
    source = Path(source_path).resolve()
    if not source.is_file():
        raise FileNotFoundError("The uploaded evidence file is unavailable.")
    original_filename = safe_filename(filename or source.name)
    extension = Path(original_filename).suffix.lower() or None
    size_bytes = source.stat().st_size
    if size_bytes <= 0:
        raise ValueError("Evidence file is empty.")
    digest = sha256_file(source)
    detected_mime_type = detect_mime_type(source, original_filename)
    declared_mime_type = mime_type
    effective_mime_type = detected_mime_type or declared_mime_type or mimetypes.guess_type(original_filename)[0]
    metadata = dict(acquisition_metadata or {})
    metadata.update({
        "declared_mime_type": declared_mime_type,
        "detected_mime_type": detected_mime_type,
        "mime_type_match": (
            detected_mime_type == declared_mime_type
            if detected_mime_type and declared_mime_type
            else None
        ),
    })
    evidence_id = f"DG-EV-{uuid.uuid4().hex[:12].upper()}"
    relative_original = Path("originals") / evidence_id / original_filename
    relative_working = Path("working") / evidence_id / original_filename
    original = (EVIDENCE_VAULT / relative_original).resolve()
    working = (EVIDENCE_VAULT / relative_working).resolve()
    for target in (original, working):
        if EVIDENCE_VAULT.resolve() not in target.parents:
            raise ValueError("Evidence path escaped the private vault.")
    original.parent.mkdir(parents=True, exist_ok=False)
    working.parent.mkdir(parents=True, exist_ok=False)
    temp_original = original.with_name(f".{original.name}.{uuid.uuid4().hex}.partial")
    try:
        shutil.copyfile(source, temp_original)
        if sha256_file(temp_original) != digest:
            raise IOError("Preserved original hash did not match uploaded bytes.")
        os.replace(temp_original, original)
        shutil.copyfile(original, working)
        if sha256_file(working) != digest:
            raise IOError("Working-copy hash did not match preserved original.")
    except Exception:
        temp_original.unlink(missing_ok=True)
        original.unlink(missing_ok=True)
        working.unlink(missing_ok=True)
        raise

    evidence = Evidence(
        evidence_id=evidence_id,
        case_id=case.id if case else None,
        uploader_id=user.id,
        modality=modality.strip().upper(),
        original_filename=original_filename,
        mime_type=effective_mime_type,
        extension=extension,
        size_bytes=size_bytes,
        sha256=digest,
        status="ANALYSIS_STARTED",
        original_relative_path=relative_original.as_posix(),
        working_relative_path=relative_working.as_posix(),
        acquisition_metadata_json=canonical_json(metadata),
    )
    db.add(evidence)
    db.flush()
    _append_initial_events(db, evidence, user, case)
    append_custody_event(
        db,
        action="MIME_SIGNATURE_CHECKED",
        actor=user,
        case=case,
        evidence=evidence,
        details={
            "declared_mime_type": declared_mime_type,
            "detected_mime_type": detected_mime_type,
            "match": metadata["mime_type_match"],
        },
        commit=False,
    )
    db.commit()
    return evidence


def acquire_reference_evidence(
    db: Session,
    *,
    user: User,
    case: Case | None,
    modality: str,
    reference: str,
    acquisition_metadata: dict[str, Any] | None = None,
) -> Evidence:
    evidence_id = f"DG-EV-{uuid.uuid4().hex[:12].upper()}"
    content = reference.encode("utf-8")
    digest = sha256_bytes(content)
    evidence = Evidence(
        evidence_id=evidence_id,
        case_id=case.id if case else None,
        uploader_id=user.id,
        modality=modality.strip().upper(),
        original_filename="URL reference",
        mime_type="text/uri-list",
        extension=".url",
        size_bytes=len(content),
        sha256=digest,
        status="ANALYSIS_STARTED",
        reference_value=reference,
        acquisition_metadata_json=canonical_json(acquisition_metadata or {}),
    )
    db.add(evidence)
    db.flush()
    _append_initial_events(db, evidence, user, case)
    return evidence


def private_path(relative_path: str | None) -> Path | None:
    if not relative_path:
        return None
    candidate = (EVIDENCE_VAULT / relative_path).resolve()
    if EVIDENCE_VAULT.resolve() not in candidate.parents:
        raise ValueError("Stored evidence path is outside the private vault.")
    return candidate


def _walk(value: Any, path: str = ""):
    if isinstance(value, dict):
        for key, child in value.items():
            next_path = f"{path}.{key}" if path else str(key)
            yield next_path, key, child
            yield from _walk(child, next_path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            next_path = f"{path}[{index}]"
            yield next_path, "item", child
            yield from _walk(child, next_path)


def _first_path(report: dict[str, Any], names: set[str]) -> Any:
    for _, key, value in _walk(report):
        if key.lower() in names and value is not None and value != "":
            return value
    return None


def _extract_limitations(report: dict[str, Any]) -> list[str]:
    collected: list[str] = []
    for path, key, value in _walk(report):
        if key.lower() not in {"limitations", "limitation", "note", "important_note", "caution"}:
            continue
        values = value if isinstance(value, list) else [value]
        for item in values:
            if isinstance(item, str) and item.strip():
                collected.append(item.strip())
            elif isinstance(item, dict):
                description = item.get("description") or item.get("message") or item.get("note")
                if isinstance(description, str) and description.strip():
                    collected.append(description.strip())
    unique = list(dict.fromkeys(collected))
    unique.append("Computational findings are analytical outputs and do not independently establish authenticity, manipulation, fraud, or intent.")
    return unique[:100]


def _extract_findings(report: dict[str, Any], evidence_id: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for source_path, key, value in _walk(report):
        normalized_key = key.lower()
        if normalized_key not in {"indicators", "findings", "suspicious_indicators", "supporting_indicators", "contradicting_indicators", "non_diagnostic_indicators"}:
            continue
        entries = value if isinstance(value, list) else []
        for entry in entries:
            if len(findings) >= 150:
                return findings
            record = entry if isinstance(entry, dict) else {"observation": entry}
            observation = next((record.get(field) for field in ("observation", "description", "indicator", "name", "message", "value") if record.get(field) not in (None, "")), None)
            if observation is None:
                observation = canonical_json(record)
            declared_effect = record.get("effect") or record.get("category")
            if declared_effect:
                effect = str(declared_effect).upper()
            elif key.lower() == "suspicious_indicators" or (evidence_id and source_path.startswith("risk_assessment.indicators") ):
                effect = "SUPPORTING"
            elif "missing exif" in str(record.get("name", "")).casefold():
                effect = "NON_DIAGNOSTIC"
            else:
                effect = "UNKNOWN"
            if effect not in {"SUPPORTING", "CONTRADICTING", "NON_DIAGNOSTIC", "UNKNOWN"}:
                effect = "UNKNOWN"
            index = len(findings) + 1
            significance = record.get("significance") or "NOT_ASSESSED"
            limits = record.get("limitations")
            if not isinstance(limits, list):
                limits = ["The backend reported this indicator; interpret it with the source report's limitations."]
            if effect == "SUPPORTING":
                interpretation = "This backend-reported heuristic signal supports further review of the relevant risk hypothesis; it does not establish fraud, maliciousness, or manipulation."
            elif effect == "NON_DIAGNOSTIC":
                interpretation = "This observation is non-diagnostic by itself and does not establish manipulation or authenticity."
            else:
                interpretation = "Backend-reported indicator; the normalized record preserves the source wording without asserting independent proof."
            findings.append({
                "finding_id": f"F-{evidence_id[-8:]}-{index:03d}",
                "evidence_id": evidence_id,
                "category": source_path,
                "description": str(observation),
                "observation": str(observation),
                "interpretation": interpretation,
                "significance": str(significance).upper(),
                "diagnostic_significance": str(record.get("diagnostic_significance") or significance).upper(),
                "source_severity": record.get("severity"),
                "severity": str(record.get("severity") or "NOT_ASSESSED").upper(),
                "reliability": str(record.get("reliability") or "NOT_ASSESSED").upper(),
                "effect": effect,
                "confidence": record.get("confidence", "NOT_REPORTED"),
                "limitations": limits,
                "source": source_path,
            })
    return findings


def _model_validation(modality: str) -> dict[str, Any]:
    paths = {
        "IMAGE": PROJECT_ROOT / "ai_engine" / "models" / "deepfake_training_history.json",
        "AUDIO": PROJECT_ROOT / "ai_engine" / "audio" / "models" / "audio_classifier_metrics.json",
    }
    path = paths.get(modality)
    if not path or not path.is_file():
        return {
            "status": "VALIDATION_NOT_AVAILABLE",
            "metrics": None,
            "note": "No modality evaluation artifact was available in the project.",
        }
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {
            "status": "VALIDATION_NOT_AVAILABLE",
            "metrics": None,
            "note": "The project evaluation artifact could not be read.",
        }
    if modality == "IMAGE":
        metrics = raw.get("test_results") if isinstance(raw.get("test_results"), dict) else {}
        sample_count = raw.get("test_images")
        dataset = raw.get("dataset", "NOT_REPORTED")
    else:
        metrics = {
            key: raw.get(key)
            for key in ("test_accuracy", "confusion_matrix", "test_samples", "total_samples", "feature_dimension")
            if key in raw
        }
        sample_count = raw.get("test_samples")
        dataset = raw.get("dataset") or (
            "ASVspoof 2021 DF (named in the project limitations)"
            if any("ASVspoof 2021 DF" in str(item) for item in raw.get("limitations", []))
            else "NOT_REPORTED"
        )
    return {
        "status": "PROJECT_METRICS_AVAILABLE_CALIBRATION_NOT_VALIDATED",
        "source_file": path.relative_to(PROJECT_ROOT).as_posix(),
        "model": raw.get("model", "NOT_REPORTED"),
        "dataset": dataset,
        "test_sample_count": sample_count,
        "metrics": metrics,
        "limitations": raw.get("limitations", []),
        "calibration_status": "NOT_CONFIGURED",
        "note": "These are project-recorded evaluation metrics only; they do not establish external validity or calibrated forensic confidence.",
    }


def _model_reproducibility(modality: str, report: dict[str, Any]) -> dict[str, Any]:
    import platform
    import sys
    from importlib.metadata import PackageNotFoundError, version

    model_files = {
        "IMAGE": PROJECT_ROOT / "ai_engine" / "models" / "deepfake_resnet18_best.pth",
        "VIDEO": PROJECT_ROOT / "ai_engine" / "models" / "deepfake_resnet18_best.pth",
        "AUDIO": PROJECT_ROOT / "ai_engine" / "audio" / "models" / "audio_deepfake_classifier.joblib",
    }
    model_path = model_files.get(modality)
    metadata = report.get("metadata") if isinstance(report.get("metadata"), dict) else {}
    dimensions = _first_path(report, {"input_dimensions", "frame_dimensions"})
    if dimensions is None and (metadata.get("width") is not None or metadata.get("height") is not None):
        dimensions = {"width": metadata.get("width"), "height": metadata.get("height")}
    versions: dict[str, str] = {}
    for package in ("torch", "torchvision", "Pillow", "numpy", "opencv-python", "scikit-learn"):
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            continue
    model_name = _first_path(report, {"model", "model_name", "architecture"})
    framework = "torch" if modality in {"IMAGE", "VIDEO"} else ("scikit-learn" if modality == "AUDIO" else "NOT_REPORTED")
    calibration = _first_path(report, {"calibration"})
    calibration = calibration if isinstance(calibration, dict) else {}
    return {
        "model_name": model_name or "NOT_REPORTED",
        "model_version": _first_path(report, {"model_version"}) or "NOT_REPORTED",
        "weights_sha256": sha256_file(model_path) if model_path and model_path.is_file() else "NOT_REPORTED",
        "framework": framework,
        "framework_version": versions.get("torch" if framework == "torch" else "scikit-learn", "NOT_REPORTED"),
        "package_versions": versions,
        "python_version": sys.version.split()[0],
        "platform": platform.platform(),
        "device": _first_path(report, {"device", "inference_device"}) or "NOT_REPORTED",
        "input_dimensions": dimensions or "NOT_REPORTED",
        "preprocessing_version": _first_path(report, {"preprocessing_version", "preprocess_version"}) or "NOT_REPORTED",
        "threshold_version": _first_path(report, {"threshold_version"}) or "NOT_REPORTED",
        "calibration_version": calibration.get("artifact_schema_version", "NOT_CONFIGURED"),
        "calibration_method": calibration.get("method", "NOT_CONFIGURED"),
        "calibration_status": calibration.get("status", "NOT_CONFIGURED"),
        "calibration_evaluation_sample_count": calibration.get("evaluation_sample_count"),
    }


def _calibration_metadata(modality: str, classification: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    calibration = classification.get("calibration")
    if not isinstance(calibration, dict):
        calibration = report.get("calibration")
    if not isinstance(calibration, dict):
        calibration = {}
    modality = modality.upper()
    rule_modalities = {"URL", "APK", "TEXT", "PROVENANCE"}
    status = classification.get("calibration_status") or calibration.get("status") or report.get("calibration_status")
    defaults_by_modality = {
        "IMAGE": "NOT_CONFIGURED",
        "VIDEO": "INSUFFICIENT_DATA",
        "AUDIO": "INSUFFICIENT_DATA",
        "FUSION": "INSUFFICIENT_DATA",
    }
    if modality in rule_modalities:
        status = "NOT_APPLICABLE"
    elif modality == "FUSION":
        status = "INSUFFICIENT_DATA"
    elif status in (None, "CALIBRATION_NOT_AVAILABLE", "NOT_VALIDATED"):
        status = "NOT_APPLICABLE" if modality in rule_modalities else defaults_by_modality.get(modality, "NOT_CONFIGURED")
    status = {
        "NOT_CALIBRATED": "INSUFFICIENT_DATA",
        "CALIBRATING": "INSUFFICIENT_DATA",
        "VALIDATION_PENDING": "INSUFFICIENT_DATA",
        "VALIDATION_FAILED": "EVALUATION_FAILED",
        "ARTIFACT_INVALID": "INVALID_ARTIFACT",
    }.get(status, status)
    if status not in {
        "NOT_CONFIGURED", "INVALID_ARTIFACT", "MODEL_MISMATCH", "INSUFFICIENT_DATA",
        "EVALUATION_FAILED", "CALIBRATED", "NOT_APPLICABLE",
    }:
        status = "NOT_APPLICABLE" if modality in rule_modalities else defaults_by_modality.get(modality, "NOT_CONFIGURED")
    defaults = {
        "IMAGE": (
            "No compatible image calibration artifact is configured for this checkpoint.",
            "Provide rights-reviewed calibration and independent evaluation manifests, then run the image calibration CLI.",
        ),
        "VIDEO": (
            "Video frame scores are temporally aggregated; no video-level calibration artifact is configured.",
            "Use a separately labeled, source-disjoint video calibration and evaluation set before reporting video probabilities.",
        ),
        "AUDIO": (
            "No compatible audio calibration artifact or speaker-disjoint evaluation is configured.",
            "Provide rights-reviewed speaker-disjoint calibration and evaluation manifests for the active audio model.",
        ),
        "FUSION": (
            "Case fusion is categorical correlation and has no calibrated joint case-level model.",
            "Do not interpret fusion as a calibrated probability; labeled independent multimodal case data is required.",
        ),
    }
    default_reason, default_next = defaults.get(
        modality.upper(),
        (
            "This modality reports rule-based or observed evidence and has no calibrated probability model configured.",
            "Keep findings as indicators; a probability requires a specified model and independent rights-reviewed labeled data.",
        ),
    )
    compatible = calibration.get("artifact_compatible") is True
    evaluation_complete = calibration.get("evaluation_complete") is True
    integrity_verified = calibration.get("integrity_verified") is True
    if status == "CALIBRATED" and not (compatible and evaluation_complete and integrity_verified):
        status = "INVALID_ARTIFACT"
    return {
        "status": status,
        "method": calibration.get("method"),
        "probability_applicable": modality not in rule_modalities and modality != "FUSION",
        "model_identifier": calibration.get("model_identifier"),
        "model_version": calibration.get("model_version"),
        "artifact_schema_version": calibration.get("artifact_schema_version"),
        "artifact_id": calibration.get("artifact_id"),
        "integrity_verified": integrity_verified,
        "checkpoint_sha256": calibration.get("checkpoint_sha256"),
        "class_names": calibration.get("class_names"),
        "preprocessing_version": calibration.get("preprocessing_version"),
        "temperature": calibration.get("temperature"),
        "artifact_compatible": compatible,
        "evaluation_complete": evaluation_complete,
        "training_sample_count": calibration.get("training_sample_count"),
        "calibration_sample_count": calibration.get("calibration_sample_count"),
        "evaluation_sample_count": calibration.get("evaluation_sample_count"),
        "training_data": calibration.get("training_data"),
        "calibration_data": calibration.get("calibration_data"),
        "evaluation_data": calibration.get("evaluation_data"),
        "fit_metrics": calibration.get("fit_metrics"),
        "metrics": calibration.get("metrics"),
        "reason": calibration.get("reason") or default_reason,
        "next_action": calibration.get("next_action") or default_next,
    }


def normalize_analysis(
    analysis: Analysis,
    evidence: Evidence,
    report: dict[str, Any],
) -> dict[str, Any]:
    try:
        acquisition_metadata = json.loads(evidence.acquisition_metadata_json or "{}")
    except json.JSONDecodeError:
        acquisition_metadata = {}
    if not isinstance(acquisition_metadata, dict):
        acquisition_metadata = {}
    classification = {}
    for key in ("deepfake_classification", "ai_classification", "classification", "risk_assessment"):
        candidate = report.get(key)
        if isinstance(candidate, dict):
            classification = candidate
            break
    if not classification:
        for key in ("image", "image_analysis", "video", "video_analysis", "audio"):
            candidate = report.get(key)
            if isinstance(candidate, dict):
                for nested in ("deepfake_classification", "ai_classification", "classification", "temporal_analysis"):
                    if isinstance(candidate.get(nested), dict):
                        classification = candidate[nested]
                        break
            if classification:
                break
    prediction = analysis.prediction or classification.get("prediction") or "NOT_REPORTED"
    model_probability = next((classification.get(key) for key in ("fake_probability", "mean_fake_probability") if classification.get(key) is not None), None)
    score = next((classification.get(key) for key in ("fake_probability", "mean_fake_probability", "risk_score", "score") if classification.get(key) is not None), analysis.risk_score)
    calibration_metadata = _calibration_metadata(evidence.modality, classification, report)
    calibration_status = calibration_metadata["status"]
    findings = _extract_findings(report, evidence.evidence_id)
    source_entries = report.get("evidence")
    observations = []
    if isinstance(source_entries, list):
        observations.extend({"source": "backend_report.evidence", "observation": str(item)} for item in source_entries if isinstance(item, (str, int, float)))
    if acquisition_metadata.get("mime_type_match") is False:
        observations.append({
            "source": "acquisition.mime_signature_check",
            "observation": "The declared MIME type differs from the detected byte-signature type.",
            "declared_mime_type": acquisition_metadata.get("declared_mime_type"),
            "detected_mime_type": acquisition_metadata.get("detected_mime_type"),
            "interpretation": "This is a file-label discrepancy only; it does not by itself establish tampering or malicious content.",
        })
    for source_path, key, value in _walk(report):
        if key.lower() in {"observations", "technical_observations"} and isinstance(value, list):
            observations.extend({"source": source_path, "observation": item} for item in value if isinstance(item, (str, int, float, dict)))
    original = private_path(evidence.original_relative_path)
    working = private_path(evidence.working_relative_path)
    original_hash = sha256_file(original) if original and original.is_file() else None
    working_hash = sha256_file(working) if working and working.is_file() else None
    if evidence.modality == "URL" and evidence.reference_value is not None:
        reference_hash = sha256_bytes(evidence.reference_value.encode("utf-8"))
        integrity = "VERIFIED" if reference_hash == evidence.sha256 else "INTEGRITY_UNVERIFIED"
    else:
        integrity = "VERIFIED" if original_hash == evidence.sha256 and working_hash == evidence.sha256 else "INTEGRITY_UNVERIFIED"
    limitations = _extract_limitations(report)
    if acquisition_metadata.get("mime_type_match") is False:
        limitations.append("The submitted MIME label differed from the detected file signature; this discrepancy is not, by itself, evidence of manipulation.")
    reproducibility = _model_reproducibility(evidence.modality, report)
    supporting = [item for item in findings if item["effect"] == "SUPPORTING"]
    contradicting = [item for item in findings if item["effect"] == "CONTRADICTING"]
    non_diagnostic = [item for item in findings if item["effect"] == "NON_DIAGNOSTIC"]
    recommendations = [
        "Have a qualified examiner review the source report and supporting artifacts.",
        "Compare with independent source material where available.",
    ]
    created_at = analysis.created_at or evidence.analyzed_at or evidence.acquired_at
    calibrated_probability = classification.get("calibrated_probability")
    if (
        calibration_status != "CALIBRATED"
        or not calibration_metadata["artifact_compatible"]
        or not calibration_metadata["evaluation_complete"]
        or isinstance(calibrated_probability, bool)
        or not isinstance(calibrated_probability, (int, float))
        or not 0 <= float(calibrated_probability) <= 1
    ):
        calibrated_probability = None
    return {
        "evidence_id": evidence.evidence_id,
        "case_id": evidence.case_id,
        "modality": evidence.modality,
        "timestamp": utc_iso(created_at),
        "analysis_status": evidence.status,
        "method": _first_path(report, {"method", "analysis_method", "method_name"}) or "NOT_REPORTED",
        "tool": {"name": "DeepGuard AI", "version": "1.0.0"},
        "model_version": reproducibility.get("model_version", "NOT_REPORTED"),
        "acquisition": {
            "acquired_at": utc_iso(evidence.acquired_at),
            "uploader_id": evidence.uploader_id,
            "original_filename": evidence.original_filename,
            "mime_type": evidence.mime_type,
            "declared_mime_type": acquisition_metadata.get("declared_mime_type"),
            "detected_mime_type": acquisition_metadata.get("detected_mime_type"),
            "mime_type_match": acquisition_metadata.get("mime_type_match"),
            "size_bytes": evidence.size_bytes,
        },
        "classification": {
            "label": prediction,
            "model_prediction": prediction,
            "model_score": score,
            "model_probability": model_probability,
            "model_name": classification.get("model") or classification.get("model_name") or "NOT_REPORTED",
            "calibration_status": calibration_status,
            "calibrated": calibration_status == "CALIBRATED",
        },
        "calibration_status": calibration_status,
        "calibration": calibration_metadata,
        "model_output": {
            "label": prediction,
            "raw_score": score,
            "raw_model_probability": model_probability,
            "calibrated_probability": calibrated_probability,
            "calibration_status": calibration_status,
            "calibration": calibration_metadata,
            "model_name": classification.get("model") or classification.get("model_name") or "NOT_REPORTED",
        },
        "engineering_score": {"status": "NOT_USED", "value": None},
        "findings": findings,
        "observations": observations,
        "supporting_evidence": supporting,
        "contradicting_evidence": contradicting,
        "non_diagnostic_evidence": non_diagnostic,
        "supporting_indicators": supporting,
        "contradicting_indicators": contradicting,
        "non_diagnostic_indicators": non_diagnostic,
        "unknown_indicators": [item for item in findings if item["effect"] == "UNKNOWN"],
        "confidence": {
            "level": "MODEL_OUTPUT_CALIBRATED" if calibrated_probability is not None else "NOT_VALIDATED",
            "model_output": classification.get("confidence"),
            "calibration_status": calibration_status,
            "calibrated_probability": calibrated_probability,
            "explanation": (
                "The calibrated probability is specific to the documented model and evaluation domain; it is not forensic certainty."
                if calibrated_probability is not None
                else calibration_metadata["reason"]
            ),
        },
        "evidence_quality": {
            "level": "UNASSESSED",
            "integrity_status": integrity,
            "size_bytes": evidence.size_bytes,
            "analysis_coverage": _first_path(report, {"analysis_coverage", "coverage_percent", "coverage_percentage"}) or "NOT_REPORTED",
            "explanation": "Integrity was checked by hashing the preserved original and working copy. No validated evidence-quality scoring model is configured.",
        },
        "uncertainty": {
            "status": "NOT_QUANTIFIED",
            "confidence": "NOT_VALIDATED",
            "evidence_coverage": _first_path(report, {"analysis_coverage", "coverage_percent", "coverage_percentage"}) or "NOT_REPORTED",
            "factors": [
                calibration_metadata["reason"],
                "Evidence quality is not scored by a validated quality procedure.",
                "Modality-specific findings may be incomplete or non-diagnostic.",
            ],
        },
        "limitations": limitations,
        "recommendation": recommendations[0],
        "recommendations": recommendations,
        "controlled_assessment": "INCONCLUSIVE",
        "explainability": report.get("explainable_ai", report.get("explainability", {})),
        "integrity": {
            "algorithm": "SHA-256",
            "submitted_sha256": evidence.sha256,
            "preserved_original_sha256": original_hash,
            "working_copy_sha256": working_hash,
            "status": integrity,
            "original_status": "PRESERVED_SEPARATELY",
            "basis": "SHA-256 of submitted URL reference" if evidence.modality == "URL" else "SHA-256 comparison of preserved original and working copy",
        },
        "chain_of_custody": {"chain_key": _chain_key(evidence.case_id, evidence.evidence_id)},
        "reproducibility": {
            **reproducibility,
            "software": "DeepGuard AI",
            "software_version": "1.0.0",
            "input_sha256": evidence.sha256,
            "analysis_timestamp": utc_iso(evidence.analyzed_at),
        },
        "model_validation": {
            **_model_validation(evidence.modality),
            "calibration": calibration_metadata,
        },
    }


def complete_evidence_analysis(
    db: Session,
    *,
    evidence: Evidence,
    analysis: Analysis,
    user: User,
    report: dict[str, Any],
) -> dict[str, Any]:
    analysis.sha256 = evidence.sha256
    analysis.filename = evidence.original_filename
    classification = {}
    for key in ("deepfake_classification", "ai_classification", "classification", "risk_assessment"):
        candidate = report.get(key)
        if isinstance(candidate, dict):
            classification = candidate
            break
    report["calibration"] = _calibration_metadata(evidence.modality, classification, report)
    analysis.result_json = canonical_json(report)
    db.add(analysis)
    db.flush()
    evidence.analysis_id = analysis.id
    evidence.status = "ANALYSIS_COMPLETED"
    evidence.analyzed_at = datetime.now(timezone.utc)
    normalized = normalize_analysis(analysis, evidence, report)
    evidence.normalized_result_json = canonical_json(normalized)
    append_custody_event(
        db,
        action="ANALYSIS_COMPLETED",
        actor=user,
        evidence=evidence,
        details={"analysis_id": analysis.id, "modality": evidence.modality, "sha256": evidence.sha256},
        commit=False,
    )
    db.commit()
    db.refresh(analysis)
    db.refresh(evidence)
    return normalized


def mark_evidence_analysis_failed(
    db: Session,
    *,
    evidence: Evidence | None,
    user: User | None,
    error: Exception,
) -> None:
    if evidence is None:
        return
    try:
        evidence.status = "ANALYSIS_FAILED"
        append_custody_event(
            db,
            action="ANALYSIS_FAILED",
            actor=user,
            evidence=evidence,
            details={"error_type": type(error).__name__},
            commit=False,
        )
        db.commit()
    except Exception:
        db.rollback()


def serialize_evidence(evidence: Evidence, *, include_private_paths: bool = False) -> dict[str, Any]:
    try:
        metadata = json.loads(evidence.acquisition_metadata_json or "{}")
    except json.JSONDecodeError:
        metadata = {}
    output = {
        "evidence_id": evidence.evidence_id,
        "storage_identifier": evidence.evidence_id,
        "case_id": evidence.case_id,
        "analysis_id": evidence.analysis_id,
        "uploader_id": evidence.uploader_id,
        "modality": evidence.modality,
        "original_filename": evidence.original_filename,
        "mime_type": evidence.mime_type,
        "extension": evidence.extension,
        "size_bytes": evidence.size_bytes,
        "sha256": evidence.sha256,
        "acquired_at": utc_iso(evidence.acquired_at),
        "analyzed_at": utc_iso(evidence.analyzed_at) if evidence.analyzed_at else None,
        "status": evidence.status,
        "reference_value": evidence.reference_value,
        "acquisition_metadata": metadata,
    }
    if evidence.normalized_result_json:
        try:
            output["forensic_result"] = json.loads(evidence.normalized_result_json)
        except json.JSONDecodeError:
            output["forensic_result"] = None
    if include_private_paths:
        output["original_relative_path"] = evidence.original_relative_path
        output["working_relative_path"] = evidence.working_relative_path
    return output


def serialize_custody_event(event: ChainOfCustodyEvent) -> dict[str, Any]:
    try:
        details = json.loads(event.details_json or "{}")
    except json.JSONDecodeError:
        details = {}
    return {
        "event_id": event.event_id,
        "evidence_id": event.evidence_id,
        "case_id": event.case_id,
        "actor": event.actor_user_id,
        "action": event.action,
        "sequence_no": event.sequence_no,
        "timestamp": utc_iso(event.timestamp),
        "details": details,
        "previous_event_hash": event.previous_event_hash,
        "event_hash": event.event_hash,
    }


def verify_custody_events(events: list[ChainOfCustodyEvent]) -> dict[str, Any]:
    ordered = sorted(events, key=lambda row: (row.chain_key, row.sequence_no))
    expected_by_chain: dict[str, tuple[int, str | None]] = {}
    problems: list[dict[str, Any]] = []
    for row in ordered:
        expected_sequence, previous_hash = expected_by_chain.get(row.chain_key, (1, None))
        if row.sequence_no != expected_sequence:
            problems.append({"event_id": row.event_id, "problem": "SEQUENCE_GAP_OR_REORDER"})
        if row.previous_event_hash != previous_hash:
            problems.append({"event_id": row.event_id, "problem": "PREVIOUS_HASH_MISMATCH"})
        try:
            details = json.loads(row.details_json)
        except json.JSONDecodeError:
            details = None
        timestamp = utc_iso(row.timestamp)
        payload = _event_payload(
            event_id=row.event_id,
            chain_key=row.chain_key,
            sequence_no=row.sequence_no,
            evidence_id=row.evidence_id,
            case_id=row.case_id,
            actor_user_id=row.actor_user_id,
            action=row.action,
            timestamp=timestamp,
            details=details,
            previous_event_hash=row.previous_event_hash,
        )
        if event_hash(payload) != row.event_hash:
            problems.append({"event_id": row.event_id, "problem": "EVENT_HASH_MISMATCH"})
        expected_by_chain[row.chain_key] = (row.sequence_no + 1, row.event_hash)
    return {
        "valid": not problems,
        "event_count": len(ordered),
        "chains_checked": len(expected_by_chain),
        "problems": problems,
        "scope_note": "Hash chaining detects edits, sequence gaps, and reordering within the supplied database snapshot. An externally stored checkpoint is required to detect deletion of a final tail event.",
    }
