from pathlib import Path
import json
import logging
import asyncio
import os
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from ai_engine.audio.feature_extractor import extract_audio_features
from ai_engine.audio.visualization import generate_audio_visualizations
from ai_engine.audio.classifier import classify_audio
from ai_engine.audio.live_detector import classify_pcm_window

from backend.app.database.database import get_db
from backend.app.database.models import Analysis, Case, LiveShieldSession, User
from backend.app.database.database import SessionLocal
from backend.app.dependencies import get_current_user
from backend.app.database.models import RevokedToken
from backend.app.security import decode_access_token
from backend.app.services.case_access import get_accessible_case
from backend.app.services.liveshield_service import append_liveshield_event, serialize_liveshield_event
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


router = APIRouter(
    prefix="/api/audio",
    tags=["Audio Analysis"],
)

logger = logging.getLogger(__name__)

LIVE_SAMPLE_RATE = 16_000
LIVE_SAMPLE_WIDTH = 2
LIVE_WINDOW_BYTES = LIVE_SAMPLE_RATE * LIVE_SAMPLE_WIDTH * 4
LIVE_HOP_BYTES = LIVE_SAMPLE_RATE * LIVE_SAMPLE_WIDTH * 2
LIVE_MAX_CHUNK_BYTES = LIVE_SAMPLE_RATE * LIVE_SAMPLE_WIDTH * 2
LIVE_MAX_DURATION_SECONDS = 30 * 60
_active_live_users: set[str] = set()
_live_request_times: dict[str, deque[float]] = defaultdict(deque)


BASE_DIR = Path(__file__).resolve().parents[3]

STORAGE_DIR = BASE_DIR / "storage"
AUDIO_UPLOAD_DIR = STORAGE_DIR / "audio"
AUDIO_FORENSICS_DIR = STORAGE_DIR / "audio_forensics"

AUDIO_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_FORENSICS_DIR.mkdir(parents=True, exist_ok=True)


ALLOWED_EXTENSIONS = {
    ".wav",
    ".mp3",
    ".m4a",
    ".flac",
    ".ogg",
}

MAX_FILE_SIZE = 100 * 1024 * 1024


def _live_allowed_origins() -> set[str]:
    configured = os.getenv(
        "DEEPGUARD_CORS_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:5500,http://localhost:5500",
    )
    return {origin.strip() for origin in configured.split(",") if origin.strip()}


@router.websocket("/live/ws")
async def monitor_live_call_audio(websocket: WebSocket):
    """Screen user-shared call audio in memory; session model outputs may be persisted."""
    origin = websocket.headers.get("origin", "")
    if origin not in _live_allowed_origins():
        await websocket.close(code=1008, reason="Browser origin is not allowed.")
        return

    await websocket.accept()
    user_id = None
    try:
        try:
            auth_frame = await asyncio.wait_for(websocket.receive(), timeout=8)
            if auth_frame.get("type") == "websocket.disconnect":
                return
            if auth_frame.get("type") != "websocket.receive" or not isinstance(auth_frame.get("text"), str):
                raise ValueError("A text authentication frame is required.")
            auth_text = auth_frame["text"]
            if len(auth_text) > 4096:
                raise ValueError("Authentication frame is too large.")
            auth_message = json.loads(auth_text)
        except (asyncio.TimeoutError, ValueError):
            await websocket.close(code=4401, reason="Authentication is required.")
            return
        token = auth_message.get("token") if isinstance(auth_message, dict) and auth_message.get("type") == "auth" else None
        liveshield_session_id = auth_message.get("session_id") if isinstance(auth_message, dict) else None
        payload = decode_access_token(token) if isinstance(token, str) else None
        if not payload or not payload.get("sub") or not payload.get("jti"):
            await websocket.close(code=4401, reason="The session is invalid or expired.")
            return

        with SessionLocal() as db:
            user = db.query(User).filter(User.id == payload["sub"]).first()
            revoked = db.query(RevokedToken.token_id).filter(RevokedToken.token_id == payload["jti"]).first()
            if user is None or not user.is_active or revoked:
                await websocket.close(code=4401, reason="The session is invalid or signed out.")
                return
            user_id = user.id
            if liveshield_session_id:
                live_session = db.query(LiveShieldSession).filter(
                    LiveShieldSession.session_id == liveshield_session_id,
                    LiveShieldSession.owner_id == user.id,
                    LiveShieldSession.status == "ACTIVE",
                    LiveShieldSession.audio_enabled.is_(True),
                ).first()
                if live_session is None or (live_session.case_id and get_accessible_case(db, case_id=live_session.case_id, user=user) is None):
                    await websocket.close(code=4404, reason="LiveShield audio session is unavailable.")
                    return
                append_liveshield_event(
                    db,
                    session=live_session,
                    event_type="audio_stream_connected",
                    modality="audio",
                    payload={"raw_media_stored": False},
                )
                db.commit()

        if user_id in _active_live_users:
            await websocket.close(code=1013, reason="A live call monitor is already active for this account.")
            return
        _active_live_users.add(user_id)
        await websocket.send_json({
            "type": "ready",
            "modality": "audio-only",
            "window_seconds": 4,
            "update_seconds": 2,
            "audio_retained": False,
            "calibrated": False,
            "session_id": liveshield_session_id,
            "message": "Call audio monitor connected. Video is not analyzed." if not liveshield_session_id else "LiveShield audio stream connected. Raw audio is not retained; the detector is experimental and uncalibrated.",
        })

        audio_buffer = bytearray()
        started_at = time.monotonic()
        high_signal_streak = 0
        first_high_event_id = None
        alert_written_for_streak = False
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break
            if message.get("text"):
                try:
                    command = json.loads(message["text"])
                except json.JSONDecodeError:
                    await websocket.send_json({"type": "error", "code": "invalid_message", "message": "Unsupported live-monitor message."})
                    continue
                if isinstance(command, dict) and command.get("type") == "stop":
                    break
                await websocket.send_json({"type": "error", "code": "invalid_message", "message": "Only audio chunks and stop are accepted."})
                continue

            chunk = message.get("bytes")
            if not isinstance(chunk, bytes) or not chunk or len(chunk) > LIVE_MAX_CHUNK_BYTES or len(chunk) % LIVE_SAMPLE_WIDTH:
                await websocket.send_json({"type": "error", "code": "invalid_audio_chunk", "message": "Audio chunks must be non-empty mono PCM16 and no longer than two seconds."})
                await websocket.close(code=1008, reason="Invalid audio chunk.")
                break
            if time.monotonic() - started_at > LIVE_MAX_DURATION_SECONDS:
                await websocket.send_json({"type": "stopped", "message": "The 30-minute local monitoring limit was reached."})
                break

            now = time.monotonic()
            event_times = _live_request_times[user_id]
            while event_times and event_times[0] < now - 60:
                event_times.popleft()
            if len(event_times) >= 90:
                await websocket.send_json({"type": "error", "code": "rate_limited", "message": "Live audio is arriving too quickly. Stop and restart the monitor."})
                await websocket.close(code=1013, reason="Live audio rate limit exceeded.")
                break
            event_times.append(now)

            audio_buffer.extend(chunk)
            if len(audio_buffer) > LIVE_WINDOW_BYTES:
                del audio_buffer[:-LIVE_WINDOW_BYTES]
            if len(audio_buffer) >= LIVE_WINDOW_BYTES:
                try:
                    result = await asyncio.to_thread(classify_pcm_window, bytes(audio_buffer[-LIVE_WINDOW_BYTES:]))
                except Exception:
                    logger.exception("Live-call audio screening failed")
                    await websocket.send_json({"type": "error", "code": "detector_unavailable", "message": "The local audio detector could not analyze this call window. No authenticity assessment is available."})
                    await websocket.close(code=1011, reason="Local detector unavailable.")
                    break
                alert_metadata = {}
                session_events = []
                if liveshield_session_id:
                    with SessionLocal() as event_db:
                        live_session = event_db.query(LiveShieldSession).filter(
                            LiveShieldSession.session_id == liveshield_session_id,
                            LiveShieldSession.owner_id == user_id,
                            LiveShieldSession.status == "ACTIVE",
                        ).first()
                        if live_session:
                            result_event = append_liveshield_event(
                                event_db,
                                session=live_session,
                                event_type="analysis_result",
                                modality="audio",
                                payload={
                                    key: result.get(key)
                                    for key in ("signal", "prediction", "fake_probability", "calibrated_fake_probability", "calibration_status", "duration_seconds", "calibrated", "processing_latency_ms", "model", "model_version")
                                    if key in result
                                },
                            )
                            session_events.append(serialize_liveshield_event(result_event))
                            if result.get("signal") == "possible_synthetic":
                                if high_signal_streak == 0:
                                    first_high_event_id = result_event.event_id
                                high_signal_streak += 1
                                if high_signal_streak >= 2 and not alert_written_for_streak:
                                    alert_event = append_liveshield_event(
                                        event_db,
                                        session=live_session,
                                        event_type="alert_created",
                                        modality="audio",
                                        payload={
                                            "title": "Repeated high raw synthetic-voice scores",
                                            "signal": "possible_synthetic",
                                            "related_event_ids": [first_high_event_id, result_event.event_id],
                                            "calibrated": False,
                                            "recommended_action": "examiner_review",
                                        },
                                    )
                                    alert_metadata = {"alert_event_id": alert_event.event_id}
                                    session_events.append(serialize_liveshield_event(alert_event))
                                    alert_written_for_streak = True
                            else:
                                high_signal_streak = 0
                                first_high_event_id = None
                                alert_written_for_streak = False
                            event_db.commit()
                if session_events:
                    alert_metadata["session_events"] = session_events
                await websocket.send_json({"type": "result", **result, **alert_metadata})
                del audio_buffer[:LIVE_HOP_BYTES]
    except WebSocketDisconnect:
        pass
    finally:
        if user_id:
            if liveshield_session_id:
                with SessionLocal() as event_db:
                    live_session = event_db.query(LiveShieldSession).filter(
                        LiveShieldSession.session_id == liveshield_session_id,
                        LiveShieldSession.owner_id == user_id,
                        LiveShieldSession.status == "ACTIVE",
                    ).first()
                    if live_session:
                        append_liveshield_event(
                            event_db,
                            session=live_session,
                            event_type="audio_stream_disconnected",
                            modality="audio",
                            payload={"raw_media_stored": False},
                        )
                        event_db.commit()
            _active_live_users.discard(user_id)
            event_times = _live_request_times.get(user_id)
            if event_times is not None:
                cutoff = time.monotonic() - 60
                while event_times and event_times[0] < cutoff:
                    event_times.popleft()
                if not event_times:
                    _live_request_times.pop(user_id, None)


def _derive_audio_risk(classification: dict) -> tuple[str | None, float | None, str]:
    """
    Preserve the classifier label without treating its output as a calibrated
    forensic risk score.
    """

    if not isinstance(classification, dict):
        return None, None, "PENDING"

    prediction = classification.get("prediction")

    fake_probability = classification.get("fake_probability")

    if fake_probability is None:
        fake_probability = classification.get("fake_prob")

    if fake_probability is None:
        return prediction, None, "PENDING"

    return prediction, None, "NOT_CALIBRATED"


@router.post("/upload")
def upload_audio(
    file: UploadFile = File(...),
    case_id: str | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Upload and analyze an audio file using the DeepGuard AI
    audio-forensics pipeline.

    When case_id is supplied, the completed analysis is automatically
    persisted against that investigation case.
    """

    # ---------------------------------------------------------
    # 1. Validate filename
    # ---------------------------------------------------------
    if not file.filename:
        raise HTTPException(
            status_code=400,
            detail="No audio file provided.",
        )

    original_filename = safe_filename(file.filename)
    extension = Path(original_filename).suffix.lower()

    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=(
                "Unsupported audio format. "
                "Supported formats: WAV, MP3, M4A, FLAC, OGG."
            ),
        )

    # ---------------------------------------------------------
    # 2. Validate optional investigation case
    # ---------------------------------------------------------
    linked_case = None

    if case_id:
        linked_case = get_accessible_case(db, case_id=case_id, user=current_user, write=True)

        if linked_case is None:
            raise HTTPException(
                status_code=404,
                detail="Specified investigation case was not found.",
            )

    # ---------------------------------------------------------
    # 3. Read and validate upload
    # ---------------------------------------------------------
    intake_path = create_intake_path(original_filename)
    evidence = None
    try:
        _file_size, uploaded_sha256 = stream_upload_to_path(
            file.file,
            intake_path,
            max_bytes=MAX_FILE_SIZE,
        )
    except UploadTooLargeError as exc:
        remove_intake_file(intake_path)
        raise HTTPException(status_code=413, detail="Audio exceeds the 100 MB maximum upload size.") from exc
    except EmptyUploadError as exc:
        remove_intake_file(intake_path)
        raise HTTPException(status_code=400, detail="Uploaded audio is empty.") from exc

    # ---------------------------------------------------------
    # 4. Generate SHA-256 fingerprint
    # ---------------------------------------------------------
    # ---------------------------------------------------------
    # 5. Create forensic storage directory
    # ---------------------------------------------------------
    try:
        evidence = acquire_file_evidence(
            db,
            user=current_user,
            case=linked_case,
            modality="AUDIO",
            filename=original_filename,
            mime_type=file.content_type,
            source_path=intake_path,
            acquisition_metadata={"declared_mime_type": file.content_type},
        )
        if evidence.sha256 != uploaded_sha256:
            raise OSError("The streamed upload hash changed during evidence acquisition.")
    finally:
        remove_intake_file(intake_path)
    sha256 = evidence.sha256
    upload_path = private_path(evidence.working_relative_path)

    audio_dir = AUDIO_FORENSICS_DIR / sha256
    audio_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    # ---------------------------------------------------------
    # 6. Save original uploaded audio
    # ---------------------------------------------------------
    # ---------------------------------------------------------
    # 7. Run audio forensic analysis
    # ---------------------------------------------------------
    try:
        features = extract_audio_features(upload_path)

        visualizations = generate_audio_visualizations(
            audio_path=upload_path,
            output_dir=audio_dir,
        )

        visualizations["waveform"] = (
            f"/storage/audio_forensics/{sha256}/waveform.png"
        )

        visualizations["spectrogram"] = (
            f"/storage/audio_forensics/{sha256}/spectrogram.png"
        )

        visualizations["mfcc"] = (
            f"/storage/audio_forensics/{sha256}/mfcc.png"
        )

        classification = classify_audio(upload_path)

    except Exception as exc:
        logger.exception("Audio forensic analysis failed")
        mark_evidence_analysis_failed(db, evidence=evidence, user=current_user, error=exc)
        raise HTTPException(
            status_code=500,
            detail="Audio forensic analysis could not be completed. Please retry or contact the system administrator.",
        )

    # ---------------------------------------------------------
    # 8. Build forensic report
    # ---------------------------------------------------------
    report = {
        "report_version": "1.0",
        "analysis_type": "AUDIO",
        "original_filename": original_filename,
        "sha256": sha256,

        "audio": {
            "features": features,
            "visualizations": visualizations,
        },

        "ai_classification": classification,

        "forensics": {
            "status": "COMPLETED",
            "waveform_analysis": "COMPLETED",
            "spectral_analysis": "COMPLETED",
            "mfcc_analysis": "COMPLETED",
            "acoustic_feature_extraction": "COMPLETED",
        },

        "evidence": [
            "Audio successfully uploaded.",
            "SHA-256 fingerprint generated.",
            "Audio acoustic features extracted.",
            "Waveform analysis completed.",
            "Spectral analysis completed.",
            "MFCC analysis completed.",
            "Audio forensic analysis completed.",
            "Waveform visualization generated.",
            "Spectrogram visualization generated.",
            "MFCC visualization generated.",
        ],
    }

    # ---------------------------------------------------------
    # 9. Save JSON forensic report
    # ---------------------------------------------------------
    try:
        report_path = EVIDENCE_VAULT / "analysis" / evidence.evidence_id / "audio_report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        prediction, risk_score, risk_level = _derive_audio_risk(classification)
        analysis_record = Analysis(
            case_id=linked_case.id if linked_case else None,
            analysis_type="AUDIO",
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
        logger.exception("Audio report persistence failed")
        mark_evidence_analysis_failed(db, evidence=evidence, user=current_user, error=exc)
        raise HTTPException(status_code=500, detail="Audio report could not be saved. Please retry or contact the system administrator.")

    # ---------------------------------------------------------
    # 12. Return API response
    # ---------------------------------------------------------
    return {
        "status": "success",
        "message": "Audio forensic analysis completed.",
        "analysis_id": analysis_record.id,
        "case_id": analysis_record.case_id,
        "analysis_type": "AUDIO",
        "filename": original_filename,
        "sha256": sha256,
        "prediction": prediction,
        "risk_score": risk_score,
        "risk_level": risk_level,
        "evidence_id": evidence.evidence_id,
        "forensic_result": forensic_result,
        "report": report,
    }
