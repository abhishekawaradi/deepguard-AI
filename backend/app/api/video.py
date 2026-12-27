from pathlib import Path
import json
import logging
import asyncio
import os
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from ai_engine.video.detector import run_video_detection
from backend.app.database.database import SessionLocal, get_db
from backend.app.database.models import Analysis, Case, LiveShieldSession, RevokedToken, User
from backend.app.dependencies import get_current_user
from backend.app.security import decode_access_token
from backend.app.services.case_access import get_accessible_case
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
from backend.app.services.liveshield_service import append_liveshield_event, serialize_liveshield_event
from realtime.camera_detector import classify_live_jpeg_frame


router = APIRouter(
    prefix="/api/video",
    tags=["Video Analysis"],
)

logger = logging.getLogger(__name__)


BASE_DIR = Path(__file__).resolve().parents[3]

STORAGE_DIR = BASE_DIR / "storage"
VIDEO_UPLOAD_DIR = STORAGE_DIR / "videos"
VIDEO_FORENSICS_DIR = STORAGE_DIR / "video_forensics"

VIDEO_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
VIDEO_FORENSICS_DIR.mkdir(parents=True, exist_ok=True)


ALLOWED_EXTENSIONS = {
    ".mp4",
    ".avi",
    ".mov",
    ".mkv",
    ".webm",
}

MAX_FILE_SIZE = 200 * 1024 * 1024
LIVE_FRAME_MAX_BYTES = 512 * 1024
LIVE_FRAME_MAX_DURATION_SECONDS = 30 * 60
_active_live_video_users: set[str] = set()
_live_video_request_times: dict[str, deque[float]] = defaultdict(deque)


def _live_video_allowed_origins() -> set[str]:
    configured = os.getenv(
        "DEEPGUARD_CORS_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:5500,http://localhost:5500",
    )
    return {origin.strip() for origin in configured.split(",") if origin.strip()}


@router.websocket("/live/ws")
async def monitor_live_call_video(websocket: WebSocket):
    """Screen sampled frames from an explicitly shared browser call window."""
    if websocket.headers.get("origin", "") not in _live_video_allowed_origins():
        await websocket.close(code=1008, reason="Browser origin is not allowed.")
        return

    await websocket.accept()
    user_id = None
    try:
        try:
            auth_frame = await asyncio.wait_for(websocket.receive(), timeout=8)
            if auth_frame.get("type") == "websocket.disconnect":
                return
            auth_text = auth_frame.get("text")
            if not isinstance(auth_text, str) or len(auth_text) > 4096:
                raise ValueError("A small text authentication frame is required.")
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
                    LiveShieldSession.video_enabled.is_(True),
                ).first()
                if live_session is None or (live_session.case_id and get_accessible_case(db, case_id=live_session.case_id, user=user) is None):
                    await websocket.close(code=4404, reason="LiveShield video session is unavailable.")
                    return
                append_liveshield_event(
                    db,
                    session=live_session,
                    event_type="video_stream_connected",
                    modality="video",
                    payload={"raw_media_stored": False},
                )
                db.commit()

        if user_id in _active_live_video_users:
            await websocket.close(code=1013, reason="A live video monitor is already active for this account.")
            return
        _active_live_video_users.add(user_id)
        await websocket.send_json({
            "type": "ready",
            "modality": "sampled-video-frame",
            "video_retained": False,
            "calibrated": False,
            "session_id": liveshield_session_id,
            "message": "Live frame screening is connected. Frames are processed in memory; no caller identity is verified.",
        })

        started_at = time.monotonic()
        frame_metadata = None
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
                    await websocket.send_json({"type": "error", "code": "invalid_message", "message": "Unsupported live-video message."})
                    continue
                if isinstance(command, dict) and command.get("type") == "stop":
                    break
                if isinstance(command, dict) and command.get("type") == "frame_meta":
                    captured_at = command.get("captured_at_ms")
                    dropped_frames = command.get("dropped_frames")
                    if (isinstance(captured_at, (int, float)) and not isinstance(captured_at, bool)
                            and 0 <= captured_at <= 9_999_999_999_999
                            and isinstance(dropped_frames, int) and not isinstance(dropped_frames, bool)
                            and 0 <= dropped_frames <= 10_000_000):
                        frame_metadata = {
                            "client_capture_timestamp_ms": int(captured_at),
                            "client_reported_dropped_frames": dropped_frames,
                        }
                        continue
                    await websocket.send_json({"type": "error", "code": "invalid_frame_metadata", "message": "Frame timestamps and drop counts are invalid."})
                    continue
                await websocket.send_json({"type": "error", "code": "invalid_message", "message": "Only sampled JPEG frames and stop are accepted."})
                continue

            frame = message.get("bytes")
            if not isinstance(frame, bytes) or not frame or len(frame) > LIVE_FRAME_MAX_BYTES:
                await websocket.send_json({"type": "error", "code": "invalid_frame", "message": "Frames must be JPEG images no larger than 512 KB."})
                await websocket.close(code=1008, reason="Invalid video frame.")
                break
            if time.monotonic() - started_at > LIVE_FRAME_MAX_DURATION_SECONDS:
                await websocket.send_json({"type": "stopped", "message": "The 30-minute monitoring limit was reached."})
                break

            now = time.monotonic()
            event_times = _live_video_request_times[user_id]
            while event_times and event_times[0] < now - 60:
                event_times.popleft()
            if len(event_times) >= 35:
                await websocket.send_json({"type": "error", "code": "rate_limited", "message": "Live video frames are arriving too quickly. Stop and restart the monitor."})
                await websocket.close(code=1013, reason="Live video frame rate limit exceeded.")
                break
            event_times.append(now)

            try:
                processing_started = time.perf_counter()
                result = await asyncio.to_thread(classify_live_jpeg_frame, frame)
                result["processing_latency_ms"] = round((time.perf_counter() - processing_started) * 1000, 1)
            except ValueError:
                await websocket.send_json({"type": "error", "code": "invalid_frame", "message": "The shared video frame is invalid or exceeds supported dimensions."})
                await websocket.close(code=1008, reason="Invalid video frame.")
                break
            except Exception:
                logger.exception("Live-call video screening failed")
                await websocket.send_json({"type": "error", "code": "detector_unavailable", "message": "The local video detector could not analyze this frame. No authenticity assessment is available."})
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
                            modality="video",
                            payload={
                                **{
                                    key: result.get(key)
                                    for key in ("signal", "prediction", "fake_probability", "calibrated_fake_probability", "calibration_status", "calibration_scope", "face_count", "calibrated", "processing_latency_ms", "model", "model_version", "model_identifier", "checkpoint_sha256", "model_status", "diagnostic", "frame_width", "frame_height")
                                    if key in result
                                },
                                **(frame_metadata or {}),
                            },
                        )
                        session_events.append(serialize_liveshield_event(result_event))
                        if result.get("signal") == "possible_visual_synthetic":
                            if high_signal_streak == 0:
                                first_high_event_id = result_event.event_id
                            high_signal_streak += 1
                            if high_signal_streak >= 2 and not alert_written_for_streak:
                                alert_event = append_liveshield_event(
                                    event_db,
                                    session=live_session,
                                    event_type="alert_created",
                                    modality="video",
                                    payload={
                                        "title": "Repeated high raw visual scores",
                                        "signal": "possible_visual_synthetic",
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
            await websocket.send_json({"type": "result", **result, **(frame_metadata or {}), **alert_metadata})
            frame_metadata = None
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
                            event_type="video_stream_disconnected",
                            modality="video",
                            payload={"raw_media_stored": False},
                        )
                        event_db.commit()
            _active_live_video_users.discard(user_id)
            event_times = _live_video_request_times.get(user_id)
            if event_times is not None:
                cutoff = time.monotonic() - 60
                while event_times and event_times[0] < cutoff:
                    event_times.popleft()
                if not event_times:
                    _live_video_request_times.pop(user_id, None)


def _storage_url(path: str | Path) -> str:
    """
    Convert a project storage filesystem path into a browser-accessible
    /storage/... URL.
    """
    path = Path(path)

    try:
        relative_path = path.resolve().relative_to(STORAGE_DIR.resolve())
    except ValueError:
        return str(path).replace("\\", "/")

    return "/storage/" + relative_path.as_posix()


def _convert_video_paths(report: dict) -> dict:
    """
    Convert internal Windows filesystem paths in the video result into
    browser-accessible /storage/... URLs.
    """
    result = dict(report)

    converted_frames = []

    for frame in result.get("frames", []):
        frame_copy = dict(frame)

        if frame_copy.get("image"):
            frame_copy["image"] = _storage_url(frame_copy["image"])

        converted_frames.append(frame_copy)

    result["frames"] = converted_frames

    gradcam = result.get("gradcam")

    if isinstance(gradcam, dict):
        gradcam_copy = dict(gradcam)

        if gradcam_copy.get("image"):
            gradcam_copy["image"] = _storage_url(
                gradcam_copy["image"]
            )

        if isinstance(gradcam_copy.get("result"), dict):
            gradcam_result = dict(gradcam_copy["result"])

            if gradcam_result.get("heatmap"):
                gradcam_result["heatmap"] = _storage_url(
                    gradcam_result["heatmap"]
                )

            gradcam_copy["result"] = gradcam_result

        result["gradcam"] = gradcam_copy

    return result


def _derive_video_risk(results: dict) -> tuple[str | None, float | None, str]:
    """
    Derive a persistence-friendly prediction, risk score and risk level
    from the aggregate video detector output.

    The detector probability is treated as a prototype classifier output,
    not calibrated forensic certainty.
    """

    temporal_analysis = results.get("temporal_analysis")

    if not isinstance(temporal_analysis, dict):
        temporal_analysis = {}

    mean_fake_probability = temporal_analysis.get("mean_fake_probability")

    if mean_fake_probability is None:
        mean_fake_probability = results.get("mean_fake_probability")

    if mean_fake_probability is None:
        video_forensics = results.get("video_forensics")

        if isinstance(video_forensics, dict):
            mean_fake_probability = video_forensics.get(
                "mean_fake_probability"
            )

    prediction = None

    if mean_fake_probability is not None:
        probability = float(mean_fake_probability)

        prediction = "fake" if probability >= 0.5 else "real"

        # This is an uncalibrated frame-model aggregate, not a forensic risk score.
        return prediction, None, "NOT_CALIBRATED"

    return None, None, "PENDING"


@router.post("/upload")
def upload_video(
    file: UploadFile = File(...),
    case_id: str | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Upload and analyze a video using the DeepGuard AI video-forensics
    pipeline.

    When case_id is supplied, the completed analysis is automatically
    persisted against that investigation case.
    """

    # ---------------------------------------------------------
    # 1. Validate filename
    # ---------------------------------------------------------
    if not file.filename:
        raise HTTPException(
            status_code=400,
            detail="No video file provided.",
        )

    original_filename = safe_filename(file.filename)
    extension = Path(original_filename).suffix.lower()

    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=(
                "Unsupported video format. "
                "Supported formats: MP4, AVI, MOV, MKV, WEBM."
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
    evidence_record = None
    try:
        _file_size, uploaded_sha256 = stream_upload_to_path(
            file.file,
            intake_path,
            max_bytes=MAX_FILE_SIZE,
        )
    except UploadTooLargeError as exc:
        remove_intake_file(intake_path)
        raise HTTPException(status_code=413, detail="Video exceeds the 200 MB maximum upload size.") from exc
    except EmptyUploadError as exc:
        remove_intake_file(intake_path)
        raise HTTPException(status_code=400, detail="Uploaded file is empty.") from exc

    # ---------------------------------------------------------
    # 4. Generate SHA-256 fingerprint
    # ---------------------------------------------------------
    try:
        evidence_record = acquire_file_evidence(
            db,
            user=current_user,
            case=linked_case,
            modality="VIDEO",
            filename=original_filename,
            mime_type=file.content_type,
            source_path=intake_path,
            acquisition_metadata={"declared_mime_type": file.content_type},
        )
        if evidence_record.sha256 != uploaded_sha256:
            raise OSError("The streamed upload hash changed during evidence acquisition.")
    finally:
        remove_intake_file(intake_path)
    sha256 = evidence_record.sha256
    upload_path = private_path(evidence_record.working_relative_path)
    video_dir = VIDEO_FORENSICS_DIR / sha256
    video_dir.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------
    # 7. Run video forensic analysis
    # ---------------------------------------------------------
    try:
        results = run_video_detection(
            video_path=upload_path,
            output_dir=video_dir,
            max_frames=20,
        )

    except Exception as exc:
        logger.exception("Video analysis failed")
        mark_evidence_analysis_failed(db, evidence=evidence_record, user=current_user, error=exc)
        raise HTTPException(
            status_code=500,
            detail="Video analysis could not be completed. Please retry or contact the system administrator.",
        )

    # ---------------------------------------------------------
    # 8. Convert filesystem paths for frontend
    # ---------------------------------------------------------
    frontend_results = _convert_video_paths(results)

    # ---------------------------------------------------------
    # 9. Build evidence summary
    # ---------------------------------------------------------
    evidence_summary = [
        "Video successfully uploaded.",
        "SHA-256 fingerprint generated.",
        "Video metadata extracted.",
        "Representative video frames extracted.",
        "Frame-level deepfake classification completed.",
        "Temporal prediction analysis completed.",
        "Face detection completed.",
        "Facial landmark extraction completed.",
        "Facial geometry analysis completed.",
        "Facial symmetry analysis completed.",
        "Landmark displacement analysis completed.",
        "Facial texture analysis completed.",
        "Facial artifact analysis completed.",
        "Representative Grad-CAM analysis completed.",
        "Video forensic analysis completed.",
    ]

    # ---------------------------------------------------------
    # 10. Build final report
    # ---------------------------------------------------------
    report = {
        "report_version": "2.0",
        "analysis_type": "VIDEO",
        "original_filename": original_filename,
        "sha256": sha256,
        "video": frontend_results,
        "evidence": evidence_summary,
    }

    # ---------------------------------------------------------
    # 11. Save JSON forensic report
    # ---------------------------------------------------------
    try:
        report_path = EVIDENCE_VAULT / "analysis" / evidence_record.evidence_id / "video_report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        prediction, risk_score, risk_level = _derive_video_risk(results)
        analysis_record = Analysis(
            case_id=linked_case.id if linked_case else None,
            analysis_type="VIDEO",
            filename=original_filename,
            sha256=sha256,
            prediction=prediction,
            risk_score=risk_score,
            risk_level=risk_level,
            result_json=json.dumps(report, default=str),
        )
        forensic_result = complete_evidence_analysis(
            db,
            evidence=evidence_record,
            analysis=analysis_record,
            user=current_user,
            report=report,
        )
    except Exception as exc:
        db.rollback()
        logger.exception("Video report persistence failed")
        mark_evidence_analysis_failed(db, evidence=evidence_record, user=current_user, error=exc)
        raise HTTPException(status_code=500, detail="Video report could not be saved. Please retry or contact the system administrator.")

    # ---------------------------------------------------------
    # 14. Return API response
    # ---------------------------------------------------------
    return {
        "status": "success",
        "message": "Video forensic analysis completed.",
        "analysis_id": analysis_record.id,
        "case_id": analysis_record.case_id,
        "prediction": prediction,
        "risk_score": risk_score,
        "risk_level": risk_level,
        "evidence_id": evidence_record.evidence_id,
        "forensic_result": forensic_result,
        "report": report,
    }
