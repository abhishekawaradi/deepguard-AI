from pathlib import Path
import logging
import os
import mimetypes
import importlib.util
import platform
import re
import shutil
from pathlib import PurePosixPath
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.api.analysis import router as analysis_router
from backend.app.api.video import router as video_router
from backend.app.api.audio import router as audio_router
from backend.app.api.url import router as url_router
from backend.app.api.fusion import router as fusion_router
from backend.app.api.apk import router as apk_router
from backend.app.api.auth import router as auth_router
from backend.app.api.cases import router as cases_router
from backend.app.api.reports import router as reports_router
from backend.app.api.provenance import router as provenance_router
from backend.app.api.text import router as text_router
from backend.app.api.forensics import router as forensics_router
from backend.app.api.calibration import router as calibration_router
from backend.app.api.chat import router as chat_router
from backend.app.api.automation import router as automation_router
from backend.app.api.liveshield import router as liveshield_router
from backend.app.core.request_limits import ChatRateLimitMiddleware, InMemoryRateLimitMiddleware, RequestBodyLimitMiddleware
from backend.app.database.database import DATABASE_PATH, engine, get_db, init_db
from backend.app.database.models import Analysis, AuditLog, Case, Evidence, User
from backend.app.dependencies import get_current_user
from backend.app.services.evidence_service import append_custody_event, sha256_file
from backend.app.services.evidence_service import EVIDENCE_VAULT
from backend.app.services.case_access import get_accessible_case
import backend.app.database.models

BASE_DIR = Path(__file__).resolve().parents[2]
STORAGE_DIR = BASE_DIR / "storage"
STORAGE_DIR.mkdir(parents=True, exist_ok=True)
logger = logging.getLogger("backend.app")

init_db()

app = FastAPI(
    title="DeepGuard AI",
    description="Multimodal Deepfake, Scam and Digital Forensics Detection System",
    version="1.0.0",
)
fastapi_app = app

CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "DEEPGUARD_CORS_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:5500,http://localhost:5500",
    ).split(",")
    if origin.strip()
]


@app.middleware("http")
async def attach_request_id(request: Request, call_next):
    supplied_id = request.headers.get("x-request-id", "").strip()
    request_id = supplied_id if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", supplied_id) else uuid4().hex
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


@app.exception_handler(Exception)
async def handle_unexpected_api_error(request: Request, exc: Exception):
    request_id = getattr(request.state, "request_id", None) or uuid4().hex
    route = request.scope.get("route")
    logger.exception(
        "Unhandled API exception request_id=%s method=%s endpoint=%s case_id=%s user_id=%s exception_type=%s",
        request_id,
        request.method,
        getattr(route, "path", request.url.path),
        request.path_params.get("case_id"),
        getattr(request.state, "user_id", None),
        type(exc).__name__,
        extra={
            "request_id": request_id,
            "method": request.method,
            "endpoint": getattr(route, "path", request.url.path),
            "case_id": request.path_params.get("case_id"),
            "user_id": getattr(request.state, "user_id", None),
            "exception_type": type(exc).__name__,
        },
    )
    return JSONResponse(
        status_code=500,
        content={"success": False, "error": "Internal server error", "request_id": request_id},
        headers={"X-Request-ID": request_id},
    )

app.include_router(auth_router)
app.include_router(cases_router)
app.include_router(reports_router)
app.include_router(analysis_router)
app.include_router(video_router)
app.include_router(audio_router)
app.include_router(url_router)
app.include_router(fusion_router)
app.include_router(apk_router)
app.include_router(provenance_router)
app.include_router(text_router)
app.include_router(forensics_router)
app.include_router(calibration_router)
app.include_router(chat_router)
app.include_router(automation_router)
app.include_router(liveshield_router)

# Keep local upload limits and per-process abuse throttles inside CORS so
# browser clients receive CORS headers on 413 and 429 responses too.
app.add_middleware(RequestBodyLimitMiddleware)
app.add_middleware(InMemoryRateLimitMiddleware)
app.add_middleware(ChatRateLimitMiddleware)


@app.get("/storage/{storage_path:path}", tags=["Protected Analysis Artifacts"])
def get_protected_analysis_artifact(
    storage_path: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    normalized = storage_path.replace("\\", "/")
    relative = PurePosixPath(normalized)
    allowed_groups = {"forensics", "audio_forensics", "video_forensics"}
    if (
        relative.is_absolute()
        or any(part in {"", ".", ".."} for part in relative.parts)
        or len(relative.parts) < 3
        or relative.parts[0] not in allowed_groups
        or not re.fullmatch(r"[a-fA-F0-9]{64}", relative.parts[1])
        or Path(relative.parts[-1]).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}
    ):
        raise HTTPException(status_code=404, detail="Analysis artifact not found.")

    storage_root = STORAGE_DIR.resolve()
    artifact_path = (storage_root / Path(*relative.parts)).resolve()
    try:
        resolved_relative = artifact_path.relative_to(storage_root).parts
    except ValueError:
        raise HTTPException(status_code=404, detail="Analysis artifact not found.")
    try:
        artifact_is_file = artifact_path.is_file()
    except OSError:
        artifact_is_file = False
    if (
        len(resolved_relative) < 3
        or resolved_relative[0] != relative.parts[0]
        or resolved_relative[1].lower() != relative.parts[1].lower()
        or not artifact_is_file
    ):
        raise HTTPException(status_code=404, detail="Analysis artifact not found.")

    digest = relative.parts[1].lower()
    evidence_rows = db.query(Evidence).filter(Evidence.sha256 == digest).all()
    evidence = None
    for candidate in evidence_rows:
        if candidate.case_id:
            authorized_case = get_accessible_case(db, case_id=candidate.case_id, user=current_user)
            if authorized_case:
                evidence = candidate
                break
        elif candidate.uploader_id == current_user.id:
            evidence = candidate
            break
    if evidence is not None:
        try:
            artifact_digest = sha256_file(artifact_path)
        except OSError:
            raise HTTPException(status_code=404, detail="Analysis artifact not found.")
        append_custody_event(
            db,
            action="ANALYSIS_ARTIFACT_ACCESSED",
            actor=current_user,
            evidence=evidence,
            details={"artifact": relative.as_posix(), "artifact_sha256": artifact_digest},
        )
    else:
        legacy_analyses = db.query(Analysis).filter(Analysis.sha256 == digest, Analysis.case_id.is_not(None)).all()
        analysis = None
        for candidate in legacy_analyses:
            authorized_case = get_accessible_case(db, case_id=candidate.case_id, user=current_user)
            if authorized_case:
                analysis = candidate
                break
        if analysis is None:
            raise HTTPException(status_code=404, detail="Analysis artifact not found.")
        db.add(AuditLog(
            user_id=current_user.id,
            action="LEGACY_ANALYSIS_ARTIFACT_ACCESSED",
            resource_type="ANALYSIS",
            resource_id=analysis.id,
            details=relative.as_posix(),
        ))
        db.commit()

    return FileResponse(
        artifact_path,
        media_type=mimetypes.guess_type(artifact_path.name)[0] or "application/octet-stream",
        filename=artifact_path.name,
    )

@app.get("/")
def root():
    return {
        "project": "DeepGuard AI",
        "status": "online",
        "version": "1.0.0",
        "message": "DeepGuard AI forensic analysis platform is running.",
    }

@app.get("/health")
def health():
    return {
        "status": "healthy",
        "service": "DeepGuard AI Backend",
    }


@app.get("/health/detailed")
def detailed_health():
    """Return operational readiness without disclosing secrets or local paths."""
    checks = {}
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        checks["database"] = {"status": "ready", "driver": engine.dialect.name}
    except Exception:
        checks["database"] = {"status": "unavailable"}

    storage_items = {
        "analysis_artifacts": STORAGE_DIR,
        "evidence_vault": EVIDENCE_VAULT,
    }
    storage_ready = True
    for name, directory in storage_items.items():
        ready = directory.is_dir() and os.access(directory, os.R_OK | os.W_OK)
        storage_ready = storage_ready and ready
        checks[name] = {"status": "ready" if ready else "unavailable"}

    def dependency_available(module_name: str) -> bool:
        try:
            return importlib.util.find_spec(module_name) is not None
        except (ImportError, ValueError, ModuleNotFoundError):
            return False

    dependencies = {
        "opencv": dependency_available("cv2"),
        "pytorch": dependency_available("torch"),
        "audio_processing": dependency_available("librosa"),
        "ocr_python": dependency_available("pytesseract"),
        "apk_parser": dependency_available("androguard"),
        "resource_monitor": dependency_available("psutil"),
    }
    tools = {
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "tesseract": shutil.which("tesseract") is not None,
    }
    model_files = {
        "image_classifier": BASE_DIR / "ai_engine" / "models" / "deepfake_resnet18_best.pth",
        "audio_classifier": BASE_DIR / "ai_engine" / "audio" / "models" / "audio_deepfake_classifier.joblib",
    }
    models = {name: {"status": "ready" if path.is_file() else "unavailable"} for name, path in model_files.items()}
    memory = {"status": "not_available"}
    if dependencies["resource_monitor"]:
        try:
            import psutil
            virtual_memory = psutil.virtual_memory()
            memory = {
                "status": "available",
                "total_bytes": int(virtual_memory.total),
                "available_bytes": int(virtual_memory.available),
                "used_percent": float(virtual_memory.percent),
            }
        except Exception:
            memory = {"status": "not_available"}
    checks["dependencies"] = dependencies
    checks["external_tools"] = tools
    checks["models"] = models
    checks["database_file"] = (
        {"status": "present" if DATABASE_PATH.is_file() else "not_initialized"}
        if engine.dialect.name == "sqlite"
        else {"status": "not_applicable"}
    )

    required_ready = checks["database"]["status"] == "ready" and storage_ready
    optional_values = [*dependencies.values(), *tools.values(), *(item["status"] == "ready" for item in models.values())]
    capabilities = "ready" if all(optional_values) else "partial"
    return {
        "status": "healthy" if required_ready else "degraded",
        "service": "DeepGuard AI Backend",
        "version": fastapi_app.version,
        "capability_status": capabilities,
        "checks": checks,
        "runtime": {
            "python_version": platform.python_version(),
            "platform": platform.system(),
            "cpu_count": os.cpu_count(),
            "memory": memory,
        },
        "notes": [
            "Optional tool or model unavailability can disable a modality without preventing API startup.",
            "Readiness checks report file/dependency presence, not model accuracy or forensic validity.",
        ],
    }


# Keep CORS outside FastAPI's error middleware so unexpected 500 responses also
# carry the allowed origin header and expose the sanitized error to the browser.
cors_app = CORSMiddleware(
    app=fastapi_app,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Preserve the FastAPI override hook used by API tests and local integrations.
cors_app.dependency_overrides = fastapi_app.dependency_overrides
app = cors_app
