from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from backend.app.database.database import get_db
from backend.app.database.models import Analysis, Case, Evidence, LiveShieldEvent, LiveShieldSession, User
from backend.app.dependencies import get_current_user
from backend.app.services.case_access import get_accessible_case
from backend.app.services.evidence_service import append_custody_event, canonical_json
from backend.app.services.liveshield_service import (
    append_liveshield_event,
    serialize_liveshield_event,
    serialize_liveshield_session,
    verify_liveshield_event_chain,
)


router = APIRouter(prefix="/api/liveshield", tags=["LiveShield"])


class StartLiveShieldSession(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str | None = Field(default=None, min_length=1, max_length=36)
    capture_source: Literal["browser_share", "local_device", "native_webrtc", "chrome_extension", "uploaded_recording"]
    audio_enabled: bool
    video_enabled: bool
    user_authorized: bool
    processing_disclosure_acknowledged: bool
    browser_capture_granted: bool = False


class LinkLiveShieldEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str = Field(min_length=1, max_length=40)
    analysis_id: str = Field(min_length=1, max_length=36)


class LiveShieldExaminerReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["potential_manipulation", "no_indicator_in_samples", "inconclusive"]
    note: str = Field(min_length=1, max_length=2_000)
    event_id: str | None = Field(default=None, max_length=36)


def _session_for_user(db: Session, session_id: str, user: User) -> LiveShieldSession:
    row = db.query(LiveShieldSession).filter(LiveShieldSession.session_id == session_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="LiveShield session not found.")
    if row.owner_id != user.id and (not row.case_id or get_accessible_case(db, case_id=row.case_id, user=user) is None):
        raise HTTPException(status_code=404, detail="LiveShield session not found.")
    return row


@router.post("/session/start", status_code=status.HTTP_201_CREATED)
def start_session(
    request: StartLiveShieldSession,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not request.user_authorized or not request.processing_disclosure_acknowledged:
        raise HTTPException(status_code=422, detail="User authorization and the processing disclosure must be acknowledged.")
    if not request.audio_enabled and not request.video_enabled:
        raise HTTPException(status_code=422, detail="Select at least one analysis stream.")
    if request.capture_source in {"browser_share", "local_device", "native_webrtc", "chrome_extension"} and not request.browser_capture_granted:
        raise HTTPException(status_code=422, detail="The browser must grant the requested media capture before a session starts.")
    if request.capture_source == "uploaded_recording" and not request.video_enabled:
        raise HTTPException(status_code=422, detail="Uploaded recording sessions currently support video analysis only.")

    if db.query(LiveShieldSession.session_id).filter(
        LiveShieldSession.owner_id == current_user.id,
        LiveShieldSession.status == "ACTIVE",
    ).first():
        raise HTTPException(status_code=409, detail="An active LiveShield session already exists for this account. Stop it before starting another.")

    linked_case = None
    if request.case_id:
        linked_case = get_accessible_case(db, case_id=request.case_id, user=current_user, write=True)
        if linked_case is None:
            raise HTTPException(status_code=404, detail="Case not found or not writable.")

    now = datetime.now(timezone.utc)
    row = LiveShieldSession(
        session_id=str(uuid.uuid4()),
        owner_id=current_user.id,
        case_id=linked_case.id if linked_case else None,
        capture_source=request.capture_source,
        status="ACTIVE",
        audio_enabled=request.audio_enabled,
        video_enabled=request.video_enabled,
        consent_json=canonical_json({
            "user_authorized": True,
            "processing_disclosure_acknowledged": True,
            "browser_capture_granted": request.browser_capture_granted,
            "attested_at": now.isoformat(),
            "raw_audio_video_retained": False,
        }),
        model_versions_json="{}",
        started_at=now,
    )
    db.add(row)
    append_liveshield_event(
        db,
        session=row,
        event_type="session_started",
        modality="session",
        payload={"capture_source": row.capture_source, "audio_enabled": row.audio_enabled, "video_enabled": row.video_enabled},
        occurred_at=now,
    )
    if linked_case:
        append_custody_event(
            db,
            action="LIVESHIELD_SESSION_STARTED",
            actor=current_user,
            case=linked_case,
            details={"session_id": row.session_id, "capture_source": row.capture_source, "media_retained": False},
            commit=False,
        )
    db.commit()
    db.refresh(row)
    return {"session": serialize_liveshield_session(row)}


@router.get("/sessions")
def list_sessions(
    case_id: str | None = Query(default=None, max_length=36),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(LiveShieldSession)
    if case_id:
        if get_accessible_case(db, case_id=case_id, user=current_user) is None:
            raise HTTPException(status_code=404, detail="Case not found.")
        query = query.filter(LiveShieldSession.case_id == case_id)
    else:
        query = query.filter(LiveShieldSession.owner_id == current_user.id)
    rows = query.order_by(LiveShieldSession.started_at.desc()).limit(100).all()
    return {"sessions": [serialize_liveshield_session(row) for row in rows], "count": len(rows)}


@router.get("/session/{session_id}/status")
def get_session_status(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _session_for_user(db, session_id, current_user)
    return {"session": serialize_liveshield_session(row)}


@router.post("/session/{session_id}/stop")
def stop_session(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _session_for_user(db, session_id, current_user)
    if row.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="LiveShield session not found.")
    if row.status == "ACTIVE":
        now = datetime.now(timezone.utc)
        row.status = "STOPPED"
        row.ended_at = now
        append_liveshield_event(db, session=row, event_type="session_stopped", modality="session", payload={}, occurred_at=now)
        case = db.query(Case).filter(Case.id == row.case_id).first() if row.case_id else None
        if case:
            append_custody_event(
                db,
                action="LIVESHIELD_SESSION_STOPPED",
                actor=current_user,
                case=case,
                details={"session_id": row.session_id, "media_retained": False},
                commit=False,
            )
        db.commit()
        db.refresh(row)
    return {"session": serialize_liveshield_session(row)}


@router.get("/session/{session_id}/events")
def get_session_events(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _session_for_user(db, session_id, current_user)
    events = (
        db.query(LiveShieldEvent)
        .filter(LiveShieldEvent.session_id == row.session_id)
        .order_by(LiveShieldEvent.sequence_no.asc())
        .limit(5_000)
        .all()
    )
    return {
        "session_id": row.session_id,
        "events": [serialize_liveshield_event(event) for event in events],
        "integrity": verify_liveshield_event_chain(events),
        "raw_media_stored": False,
    }


@router.get("/session/{session_id}/report")
def get_session_report(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _session_for_user(db, session_id, current_user)
    events = (
        db.query(LiveShieldEvent)
        .filter(LiveShieldEvent.session_id == row.session_id)
        .order_by(LiveShieldEvent.sequence_no.asc())
        .limit(5_000)
        .all()
    )
    serialized_events = [serialize_liveshield_event(event) for event in events]
    evidence_ids = sorted({
        item["payload"].get("evidence_id")
        for item in serialized_events
        if isinstance(item.get("payload"), dict) and isinstance(item["payload"].get("evidence_id"), str)
    })
    return {
        "report_version": "1.0",
        "session": serialize_liveshield_session(row),
        "events": serialized_events,
        "evidence_ids": evidence_ids,
        "event_integrity": verify_liveshield_event_chain(events),
        "raw_audio_video_included": False,
        "limitations": [
            "LiveShield is experimental and has no independent operational-call validation.",
            "Raw detector outputs are uncalibrated and do not establish authenticity, fraud, or caller identity.",
            "Audio-video lip-sync analysis is unavailable; network delay and synchronization are not independently assessed.",
            "The session event chain has no external checkpoint by default.",
        ],
    }


@router.post("/session/{session_id}/link-evidence", status_code=status.HTTP_201_CREATED)
def link_session_evidence(
    session_id: str,
    request: LinkLiveShieldEvidence,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _session_for_user(db, session_id, current_user)
    if row.case_id and get_accessible_case(db, case_id=row.case_id, user=current_user, write=True) is None:
        raise HTTPException(status_code=404, detail="LiveShield session not found.")
    if row.owner_id != current_user.id and not row.case_id:
        raise HTTPException(status_code=404, detail="LiveShield session not found.")
    evidence = db.query(Evidence).filter(Evidence.evidence_id == request.evidence_id).first()
    analysis = db.query(Analysis).filter(Analysis.id == request.analysis_id).first()
    if evidence is None or analysis is None or evidence.analysis_id != analysis.id or evidence.modality != "VIDEO":
        raise HTTPException(status_code=404, detail="Completed video evidence analysis not found.")
    if evidence.uploader_id != current_user.id:
        raise HTTPException(status_code=404, detail="Completed video evidence analysis not found.")
    if row.case_id and evidence.case_id != row.case_id:
        raise HTTPException(status_code=422, detail="Video evidence must belong to the LiveShield session case.")
    evidence_case = None
    if not row.case_id and evidence.case_id:
        evidence_case = get_accessible_case(db, case_id=evidence.case_id, user=current_user, write=True)
        if evidence_case is None:
            raise HTTPException(status_code=404, detail="Completed video evidence analysis not found.")
    event = append_liveshield_event(
        db,
        session=row,
        event_type="evidence_linked",
        modality="video",
        payload={"evidence_id": evidence.evidence_id, "analysis_id": analysis.id, "sha256": evidence.sha256},
    )
    linked_case = db.query(Case).filter(Case.id == row.case_id).first() if row.case_id else evidence_case
    if linked_case:
        append_custody_event(
            db,
            action="LIVESHIELD_EVIDENCE_LINKED",
            actor=current_user,
            case=linked_case,
            details={"session_id": row.session_id, "evidence_id": evidence.evidence_id, "analysis_id": analysis.id, "sha256": evidence.sha256},
            commit=False,
        )
    db.commit()
    return {"event": serialize_liveshield_event(event), "raw_media_stored_in_session": False}


@router.post("/session/{session_id}/review", status_code=status.HTTP_201_CREATED)
def add_examiner_review(
    session_id: str,
    request: LiveShieldExaminerReview,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Append an examiner interpretation without altering detector observations."""
    row = _session_for_user(db, session_id, current_user)
    if row.case_id and get_accessible_case(db, case_id=row.case_id, user=current_user, write=True) is None:
        raise HTTPException(status_code=404, detail="LiveShield session not found.")
    if request.event_id:
        target = db.query(LiveShieldEvent.event_id).filter(
            LiveShieldEvent.event_id == request.event_id,
            LiveShieldEvent.session_id == row.session_id,
        ).first()
        if target is None:
            raise HTTPException(status_code=404, detail="LiveShield event not found.")
    note = request.note.strip()
    if not note:
        raise HTTPException(status_code=422, detail="An examiner note is required.")
    event = append_liveshield_event(
        db,
        session=row,
        event_type="examiner_review",
        modality="review",
        payload={
            "decision": request.decision,
            "note": note,
            "reviewed_by": current_user.id,
            "related_event_id": request.event_id,
        },
    )
    if row.case_id:
        case = db.query(Case).filter(Case.id == row.case_id).first()
        if case:
            append_custody_event(
                db,
                action="LIVESHIELD_EXAMINER_REVIEW",
                actor=current_user,
                case=case,
                details={"session_id": row.session_id, "review_event_id": event.event_id, "decision": request.decision, "related_event_id": request.event_id},
                commit=False,
            )
    db.commit()
    return {"event": serialize_liveshield_event(event)}
