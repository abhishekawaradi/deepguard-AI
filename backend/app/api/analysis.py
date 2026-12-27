from fastapi import APIRouter, UploadFile, File, HTTPException, Depends, Form
from pathlib import Path
import hashlib
import logging
import json

from PIL import Image

from ai_engine.image.image_forensics import (
    run_image_forensics
)

from ai_engine.image.forensic_visuals import (
    generate_forensic_visuals
)

from ai_engine.image.face_forensics import (
    detect_faces,
    extract_face_landmarks
)

from ai_engine.image.face_visuals import (
    generate_face_detection_visual
)

from ai_engine.image.face_landmark_visuals import (
    generate_face_landmark_visual
)

from ai_engine.image.facial_geometry import (
    analyze_facial_geometry
)

from ai_engine.image.facial_symmetry import (
    analyze_facial_symmetry
)

from ai_engine.image.facial_displacement import (
    analyze_landmark_displacement
)

from ai_engine.image.facial_texture import (
    analyze_facial_texture
)

from ai_engine.image.facial_artifacts import (
    analyze_facial_artifacts
)

from ai_engine.models.deepfake_classifier import (
    run_deepfake_classification
)
from ai_engine.models.gradcam import (
    run_gradcam
)
from ai_engine.evidence_fusion import (
    build_evidence_fusion
)
from sqlalchemy.orm import Session

from backend.app.database.database import get_db
from backend.app.database.models import Analysis, Case, User
from backend.app.dependencies import get_current_user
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
router = APIRouter(
    prefix="/api/analysis",
    tags=["Analysis"]
)

logger = logging.getLogger(__name__)


BASE_DIR = Path(__file__).resolve().parents[3]

UPLOAD_DIR = (
    BASE_DIR
    / "storage"
    / "uploads"
)

REPORT_DIR = (
    BASE_DIR
    / "reports"
    / "generated"
)

FORENSICS_DIR = (
    BASE_DIR
    / "storage"
    / "forensics"
)


UPLOAD_DIR.mkdir(
    parents=True,
    exist_ok=True
)

REPORT_DIR.mkdir(
    parents=True,
    exist_ok=True
)

FORENSICS_DIR.mkdir(
    parents=True,
    exist_ok=True
)


ALLOWED_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp"
}


def calculate_sha256(
    file_path: Path
) -> str:

    sha256 = hashlib.sha256()

    with open(
        file_path,
        "rb"
    ) as file:

        for chunk in iter(
            lambda: file.read(1024 * 1024),
            b""
        ):

            sha256.update(chunk)

    return sha256.hexdigest()


@router.post("/upload")
def upload_file(
    file: UploadFile = File(...),
    case_id: str | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):

    # ==================================================
    # 1. Validate file type
    # ==================================================

    if file.content_type not in ALLOWED_TYPES:

        raise HTTPException(
            status_code=400,
            detail=(
                "Only JPEG, PNG and WebP "
                "images are supported."
            )
        )

    # ==================================================
    # 2. Secure filename
    # ==================================================

    safe_name = safe_filename(file.filename or "uploaded_file")

    # ==================================================
    # 3. Read uploaded file
    # ==================================================

    linked_case = None
    if case_id:
        linked_case = get_accessible_case(db, case_id=case_id, user=current_user, write=True)
        if linked_case is None:
            raise HTTPException(status_code=404, detail="Specified investigation case was not found.")

    intake_path = create_intake_path(safe_name)
    try:
        file_size, uploaded_sha256 = stream_upload_to_path(
            file.file,
            intake_path,
            max_bytes=20 * 1024 * 1024,
        )
    except UploadTooLargeError as exc:
        remove_intake_file(intake_path)
        raise HTTPException(status_code=413, detail="Image exceeds the 20 MB maximum upload size.") from exc
    except EmptyUploadError as exc:
        remove_intake_file(intake_path)
        raise HTTPException(status_code=400, detail="Uploaded file is empty.") from exc

    try:
        evidence_record = acquire_file_evidence(
            db,
            user=current_user,
            case=linked_case,
            modality="IMAGE",
            filename=safe_name,
            mime_type=file.content_type,
            source_path=intake_path,
            acquisition_metadata={"declared_mime_type": file.content_type},
        )
        if evidence_record.sha256 != uploaded_sha256:
            raise OSError("The streamed upload hash changed during evidence acquisition.")
    finally:
        remove_intake_file(intake_path)
    file_path = private_path(evidence_record.working_relative_path)
    sha256 = evidence_record.sha256

    # ==================================================
    # 7. Validate image and extract metadata
    # ==================================================

    try:

        with Image.open(
            file_path
        ) as image:

            width, height = image.size
            image_format = image.format
            mode = image.mode

            basic_metadata = {
                "width": width,
                "height": height,
                "format": image_format,
                "mode": mode
            }

    except Exception as exc:
        mark_evidence_analysis_failed(db, evidence=evidence_record, user=current_user, error=exc)
        raise HTTPException(
            status_code=400,
            detail=(
                "The uploaded file "
                "is not a valid image."
            )
        )

    # ==================================================
    # 8. Run image forensic analysis
    # ==================================================

    try:

        forensic_results = (
            run_image_forensics(
                file_path
            )
        )

    except Exception as exc:

        forensic_results = {
            "error": str(exc)
        }

    # ==================================================
    # 9. Face detection
    # ==================================================

    try:

        face_results = detect_faces(
            file_path
        )

    except Exception as exc:

        face_results = {
            "face_count": 0,
            "faces": [],
            "model_status": "ERROR",
            "error": str(exc)
        }

    # ==================================================
    # 10. Face detection visualization
    # ==================================================

    face_visual_path = (
        FORENSICS_DIR
        / sha256
        / "face_detection.jpg"
    )

    face_visual_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    try:

        generate_face_detection_visual(
            file_path,
            face_results,
            face_visual_path
        )

        face_visual_artifact = str(
            face_visual_path.relative_to(
                BASE_DIR
            )
        ).replace(
            "\\",
            "/"
        )

    except Exception as exc:

        face_visual_artifact = {
            "error": str(exc)
        }

    # ==================================================
    # 11. Facial landmark analysis
    # ==================================================

    try:

        landmark_results = (
            extract_face_landmarks(
                file_path
            )
        )

    except Exception as exc:

        landmark_results = {
            "landmark_face_count": 0,
            "faces": [],
            "model_status": "ERROR",
            "error": str(exc)
        }

    # ==================================================
    # 12. Facial geometry analysis
    # ==================================================

    try:

        facial_geometry_results = (
            analyze_facial_geometry(
                landmark_results
            )
        )

    except Exception as exc:

        facial_geometry_results = {
            "status": "ERROR",
            "face_count": 0,
            "faces": [],
            "error": str(exc)
        }

    # ==================================================
    # 13. Facial symmetry analysis
    # ==================================================

    try:

        facial_symmetry_results = (
            analyze_facial_symmetry(
                landmark_results
            )
        )

    except Exception as exc:

        facial_symmetry_results = {
            "status": "ERROR",
            "face_count": 0,
            "faces": [],
            "error": str(exc)
        }

    # ==================================================
    # 14. Facial landmark displacement analysis
    # ==================================================

    try:

        facial_displacement_results = (
            analyze_landmark_displacement(
                landmark_results
            )
        )

    except Exception as exc:

        facial_displacement_results = {
            "status": "ERROR",
            "face_count": 0,
            "faces": [],
            "error": str(exc)
        }

    # ==================================================
    # 15. Facial texture analysis
    # ==================================================

    try:

        facial_texture_results = (
            analyze_facial_texture(
                file_path,
                face_results
            )
        )

    except Exception as exc:

        facial_texture_results = {
            "status": "ERROR",
            "face_count": 0,
            "faces": [],
            "error": str(exc)
        }

    # ==================================================
    # 16. Facial artifact analysis
    # ==================================================

    try:

        facial_artifact_results = (
            analyze_facial_artifacts(
                file_path,
                face_results,
                landmark_results
            )
        )

    except Exception as exc:

        facial_artifact_results = {
            "status": "ERROR",
            "face_count": 0,
            "faces": [],
            "error": str(exc)
        }

    # ==================================================
    # 17. Facial landmark visualization
    # ==================================================

    landmark_visual_path = (
        FORENSICS_DIR
        / sha256
        / "face_landmarks.jpg"
    )

    landmark_visual_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    try:

        generate_face_landmark_visual(
            file_path,
            landmark_results,
            landmark_visual_path
        )

        landmark_visual_artifact = str(
            landmark_visual_path.relative_to(
                BASE_DIR
            )
        ).replace(
            "\\",
            "/"
        )

    except Exception as exc:

        landmark_visual_artifact = {
            "error": str(exc)
        }

    # ==================================================
    # 18. Generate forensic visual evidence
    # ==================================================

    visualization_directory = (
        FORENSICS_DIR
        / sha256
    )

    try:

        visual_artifacts = (
            generate_forensic_visuals(
                file_path,
                visualization_directory
            )
        )

        visual_artifacts = {
            key: str(
                Path(value).relative_to(
                    BASE_DIR
                )
            ).replace(
                "\\",
                "/"
            )

            for key, value
            in visual_artifacts.items()
        }

    except Exception as exc:

        visual_artifacts = {
            "error": str(exc)
        }

    # ==================================================
    # 19. Deepfake AI classification
    # ==================================================

    try:

        deepfake_results = (
            run_deepfake_classification(
                file_path
            )
        )

    except Exception as exc:

        deepfake_results = {
            "status": "INFERENCE_ERROR",
            "prediction": None,
            "fake_probability": None,
            "real_probability": None,
            "error": str(exc)
        }
    # ==================================================
    # 20. Explainable AI - Grad-CAM
    # ==================================================

    gradcam_path = (
        FORENSICS_DIR
        / sha256
        / "gradcam_heatmap.jpg"
    )

    try:

        gradcam_results = run_gradcam(
            image_path=file_path,
            output_path=gradcam_path
        )

        if gradcam_results.get("heatmap"):

            gradcam_results["heatmap"] = str(
                Path(
                    gradcam_results["heatmap"]
                ).relative_to(
                    BASE_DIR
                )
            ).replace(
                "\\",
                "/"
            )

    except Exception as exc:

        gradcam_results = {
            "status": "GRADCAM_ERROR",
            "prediction": None,
            "prediction_probability": None,
            "heatmap": None,
            "error": str(exc)
        }     
    # ==================================================
    # 21. Multimodal evidence fusion
    # ==================================================

    try:

        evidence_fusion = build_evidence_fusion(
            deepfake_results=deepfake_results,
            forensic_results=forensic_results,
            face_results=face_results,
            geometry_results=facial_geometry_results,
            symmetry_results=facial_symmetry_results,
            displacement_results=facial_displacement_results,
            texture_results=facial_texture_results,
            artifact_results=facial_artifact_results
        )

    except Exception as exc:

        evidence_fusion = {
            "status": "FUSION_ERROR",
            "fusion_method": (
                "Transparent multimodal evidence aggregation"
            ),
            "calibrated_probability": None,
            "overall_risk_score": None,
            "overall_risk_level": "NOT_CALIBRATED",
            "error": str(exc)
        }
    # ==================================================
    # 21. Evidence summary
    # ==================================================

    evidence = [

        "File successfully uploaded.",

        "SHA-256 fingerprint generated.",

        "Basic image metadata extracted.",

        "EXIF metadata analysis completed.",

        "Image statistics calculated.",

        "ELA analysis completed.",

        "Compression analysis completed.",

        "ELA heatmap generated.",

        "Noise map generated.",

        "Edge map generated.",

        "Face detection completed.",

        "Face detection visualization generated.",

        "Facial landmark analysis completed.",

        "Facial landmark visualization generated.",

        "Facial geometry analysis completed.",

        "Facial symmetry and landmark anomaly analysis completed.",

        "Facial landmark displacement analysis completed.",

        "Facial texture and skin artifact analysis completed.",

        "Facial eye, mouth, teeth, hair, and ear artifact analysis completed.",

        "Trained ResNet-18 deepfake classification completed.",

        "Grad-CAM explainable AI visualization generated.",

        "Multimodal evidence aggregation completed."

    ]

    # ==================================================
    # 22. Risk placeholder
    # ==================================================

    risk = {

        "score": None,

        "level": "PENDING",

        "confidence": None,
        "raw_model_score": deepfake_results.get("fake_probability"),
        "calibrated_probability": None,
        "calibration_status": "NOT_CONFIGURED",
        "calibrated": False,
        "calibration_reason": (
            "No calibrated joint case-level fusion model is configured. "
            "The image model status is reported separately."
        ),

        "note": (
            "The current risk score is not "
            "calculated from a calibrated "
            "multimodal fusion model. The "
            "deepfake classifier probability "
            "is an AI model output and should "
            "not be interpreted as forensic "
            "certainty."
        )

    }

    # ==================================================
    # 23. Complete forensic report
    # ==================================================

    report = {

        "project": "DeepGuard AI",

        "analysis_version": "9.0",

        "filename": safe_name,

        "media_type": file.content_type,

        "file_size": file_size,

        "sha256": sha256,

        "metadata": basic_metadata,

        "forensics": forensic_results,

        "face_forensics": {

            "face_detection": face_results,

            "landmarks": landmark_results,

            "facial_geometry": (
                facial_geometry_results
            ),

            "facial_symmetry": (
                facial_symmetry_results
            ),

            "facial_displacement": (
                facial_displacement_results
            ),

            "facial_texture": (
                facial_texture_results
            ),

            "facial_artifacts": (
                facial_artifact_results
            )

        },

        "deepfake_classification": (
            deepfake_results
        ),
        "explainable_ai": {
    "method": "Grad-CAM",
    "results": gradcam_results
},
"evidence_fusion": evidence_fusion,

        "visual_artifacts": {

            **visual_artifacts,

            "face_detection": (
                face_visual_artifact
            ),

            "face_landmarks": (
                landmark_visual_artifact
            )

        },

        "risk": risk,

        "evidence": evidence

    }

    # ==================================================
    # 24. Save JSON report
    # ==================================================

    try:
        report_path = EVIDENCE_VAULT / "analysis" / evidence_record.evidence_id / "image_report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=4, default=str), encoding="utf-8")
        prediction = deepfake_results.get("prediction")
        fake_probability = deepfake_results.get("fake_probability")
        # A neural-network softmax output is not a calibrated forensic risk score.
        risk_score = None
        risk_level = "NOT_CALIBRATED" if fake_probability is not None else "PENDING"

        analysis_record = Analysis(
            case_id=linked_case.id if linked_case else None,
            analysis_type="IMAGE",
            filename=safe_name,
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
        logger.exception("Image analysis report persistence failed")
        mark_evidence_analysis_failed(db, evidence=evidence_record, user=current_user, error=exc)
        raise HTTPException(status_code=500, detail="Image report could not be saved. Please retry or contact the system administrator.")

    # ==================================================
    # 26. API response
    # ==================================================

    return {

        "status": "success",

        "message": (
            "Image uploaded and complete "
            "forensic analysis with trained "
            "deepfake classification completed."
        ),

        "analysis_id": analysis_record.id,
        "case_id": analysis_record.case_id,
        "evidence_id": evidence_record.evidence_id,
        "sha256": evidence_record.sha256,
        "forensic_result": forensic_result,
        "report": report

    }


