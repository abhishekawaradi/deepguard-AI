"""Persistence helpers for consent-attested LiveShield session metadata."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from backend.app.database.models import LiveShieldEvent, LiveShieldSession
from backend.app.services.evidence_service import canonical_json, utc_iso


MAX_EVENT_PAYLOAD_BYTES = 8_192


def _event_payload(row: LiveShieldEvent) -> dict[str, Any]:
    return {
        "event_id": row.event_id,
        "session_id": row.session_id,
        "sequence_no": row.sequence_no,
        "event_type": row.event_type,
        "modality": row.modality,
        "occurred_at": utc_iso(row.occurred_at),
        "payload_json": row.payload_json,
        "previous_event_hash": row.previous_event_hash,
    }


def calculate_event_hash(row: LiveShieldEvent) -> str:
    return hashlib.sha256(canonical_json(_event_payload(row)).encode("utf-8")).hexdigest()


def append_liveshield_event(
    db: Session,
    *,
    session: LiveShieldSession,
    event_type: str,
    modality: str,
    payload: dict[str, Any] | None = None,
    occurred_at: datetime | None = None,
) -> LiveShieldEvent:
    normalized_payload = payload or {}
    payload_json = canonical_json(normalized_payload)
    if len(payload_json.encode("utf-8")) > MAX_EVENT_PAYLOAD_BYTES:
        raise ValueError("LiveShield event details exceed the size limit.")
    # Hold a session-row lock while choosing the next sequence and predecessor.
    # This serializes appends on database engines that support row-level locks.
    db.flush()
    db.query(LiveShieldSession.session_id).filter(
        LiveShieldSession.session_id == session.session_id,
    ).with_for_update().first()
    previous = (
        db.query(LiveShieldEvent)
        .filter(LiveShieldEvent.session_id == session.session_id)
        .order_by(LiveShieldEvent.sequence_no.desc())
        .first()
    )
    timestamp = occurred_at or datetime.now(timezone.utc)
    row = LiveShieldEvent(
        event_id=str(uuid.uuid4()),
        session_id=session.session_id,
        sequence_no=(previous.sequence_no + 1) if previous else 1,
        event_type=event_type,
        modality=modality,
        occurred_at=timestamp,
        payload_json=payload_json,
        previous_event_hash=previous.event_hash if previous else None,
        event_hash="",
    )
    row.event_hash = calculate_event_hash(row)
    db.add(row)
    if isinstance(normalized_payload.get("model"), str) or isinstance(normalized_payload.get("model_version"), str):
        versions = json.loads(session.model_versions_json or "{}")
        versions[modality] = {
            "model": normalized_payload.get("model"),
            "version": normalized_payload.get("model_version"),
            "reported_at": utc_iso(timestamp),
        }
        session.model_versions_json = canonical_json(versions)
    db.flush()
    return row


def serialize_liveshield_event(row: LiveShieldEvent) -> dict[str, Any]:
    try:
        payload = json.loads(row.payload_json)
    except json.JSONDecodeError:
        payload = {"status": "MALFORMED_EVENT_PAYLOAD"}
    return {
        **_event_payload(row),
        "payload": payload,
        "event_hash": row.event_hash,
        "integrity_valid": calculate_event_hash(row) == row.event_hash,
    }


def verify_liveshield_event_chain(events: list[LiveShieldEvent]) -> dict[str, Any]:
    previous_hash = None
    problems = []
    for expected_sequence, row in enumerate(events, start=1):
        if row.sequence_no != expected_sequence:
            problems.append({"event_id": row.event_id, "issue": "SEQUENCE_GAP_OR_REORDERING"})
        if row.previous_event_hash != previous_hash:
            problems.append({"event_id": row.event_id, "issue": "PREVIOUS_HASH_MISMATCH"})
        if calculate_event_hash(row) != row.event_hash:
            problems.append({"event_id": row.event_id, "issue": "EVENT_HASH_MISMATCH"})
        previous_hash = row.event_hash
    return {
        "status": "VERIFIED" if not problems else "INTEGRITY_ISSUE",
        "event_count": len(events),
        "problem_count": len(problems),
        "problems": problems,
        "external_checkpoint": "NOT_CONFIGURED",
    }


def serialize_liveshield_session(session: LiveShieldSession) -> dict[str, Any]:
    try:
        consent = json.loads(session.consent_json)
    except json.JSONDecodeError:
        consent = {"status": "MALFORMED_CONSENT_RECORD"}
    try:
        model_versions = json.loads(session.model_versions_json or "{}")
    except json.JSONDecodeError:
        model_versions = {}
    return {
        "session_id": session.session_id,
        "owner_id": session.owner_id,
        "case_id": session.case_id,
        "capture_source": session.capture_source,
        "status": session.status,
        "audio_enabled": session.audio_enabled,
        "video_enabled": session.video_enabled,
        "consent": consent,
        "model_versions": model_versions,
        "started_at": utc_iso(session.started_at),
        "ended_at": utc_iso(session.ended_at) if session.ended_at else None,
    }
