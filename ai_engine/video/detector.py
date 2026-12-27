from pathlib import Path
from typing import Any

from ai_engine.models.deepfake_classifier import run_deepfake_classification
from ai_engine.image.face_forensics import detect_faces, extract_face_landmarks
from ai_engine.image.facial_geometry import analyze_facial_geometry
from ai_engine.image.facial_symmetry import analyze_facial_symmetry
from ai_engine.image.facial_displacement import analyze_landmark_displacement
from ai_engine.image.facial_texture import analyze_facial_texture
from ai_engine.image.facial_artifacts import analyze_facial_artifacts
from ai_engine.models.gradcam import run_gradcam
from ai_engine.video.frame_extractor import (
    extract_sample_frames,
    get_video_metadata,
)
from ai_engine.video.temporal_model import analyze_temporal_predictions


def _safe_run(function, *args, default=None):
    """
    Run an individual forensic module without allowing one module
    failure to terminate the complete video analysis pipeline.
    """
    try:
        return function(*args)
    except Exception as exc:
        return {
            "status": "ERROR",
            "error": str(exc),
        }


def _has_faces(face_results: dict[str, Any]) -> bool:
    return bool(face_results.get("face_count", 0))


def _has_landmarks(landmark_results: dict[str, Any]) -> bool:
    return bool(
        landmark_results.get("total_landmarks", 0)
        or landmark_results.get("landmark_count", 0)
        or landmark_results.get("faces")
    )


def run_video_detection(
    video_path: Path,
    output_dir: Path,
    max_frames: int = 20,
) -> dict[str, Any]:
    """
    Run multimodal forensic analysis on a video.

    The video is sampled into representative frames. Each frame is
    processed through the existing DeepGuard image-analysis modules,
    followed by temporal aggregation across frames.

    These outputs are forensic evidence signals and prototype model
    outputs. They do not establish ground-truth authenticity by themselves.
    """
    video_path = Path(video_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    metadata = get_video_metadata(video_path)

    sampled_frames = extract_sample_frames(
        video_path=video_path,
        output_dir=output_dir / "frames",
        max_frames=max_frames,
    )

    frame_results: list[dict[str, Any]] = []

    for frame in sampled_frames:
        frame_path = Path(frame["path"])

        # ---------------------------------------------------------
        # 1. AI deepfake classification
        # ---------------------------------------------------------
        classification = _safe_run(
            run_deepfake_classification,
            frame_path,
            default={},
        )

        # ---------------------------------------------------------
        # 2. Face detection
        # ---------------------------------------------------------
        face_results = _safe_run(
            detect_faces,
            frame_path,
            default={},
        )

        # ---------------------------------------------------------
        # 3. Facial landmarks
        # ---------------------------------------------------------
        landmark_results = _safe_run(
            extract_face_landmarks,
            frame_path,
            default={},
        )

        # ---------------------------------------------------------
        # 4. Existing facial forensic modules
        # ---------------------------------------------------------
        if _has_landmarks(landmark_results):
            geometry = _safe_run(
                analyze_facial_geometry,
                landmark_results,
                default={},
            )

            symmetry = _safe_run(
                analyze_facial_symmetry,
                landmark_results,
                default={},
            )

            displacement = _safe_run(
                analyze_landmark_displacement,
                landmark_results,
                default={},
            )
        else:
            geometry = {
                "status": "NO_LANDMARKS",
            }
            symmetry = {
                "status": "NO_LANDMARKS",
            }
            displacement = {
                "status": "NO_LANDMARKS",
            }

        if _has_faces(face_results):
            texture = _safe_run(
                analyze_facial_texture,
                frame_path,
                face_results,
                default={},
            )

            artifacts = _safe_run(
                analyze_facial_artifacts,
                frame_path,
                face_results,
                landmark_results,
                default={},
            )
        else:
            texture = {
                "status": "NO_FACES",
            }
            artifacts = {
                "status": "NO_FACES",
            }

        # ---------------------------------------------------------
        # 5. Per-frame forensic summary
        # ---------------------------------------------------------
        face_count = int(face_results.get("face_count", 0) or 0)

        landmark_face_count = int(
            landmark_results.get("landmark_face_count", 0) or 0
        )

        landmark_faces = landmark_results.get("faces", []) or []

        landmark_count = sum(
            int(face.get("landmark_count", 0) or 0)
            for face in landmark_faces
            if isinstance(face, dict)
        )

        frame_results.append(
            {
                "index": frame["index"],
                "frame_number": frame["frame_number"],
                "timestamp_seconds": frame["timestamp_seconds"],
                "image": str(frame_path),

                "classification": classification,

                "face_detection": face_results,
                "landmarks": landmark_results,

                "forensics": {
                    "facial_geometry": geometry,
                    "facial_symmetry": symmetry,
                    "landmark_displacement": displacement,
                    "facial_texture": texture,
                    "facial_artifacts": artifacts,
                },

                "forensic_summary": {
                    "face_count": face_count,
                    "landmark_face_count": landmark_face_count,
                    "total_landmarks": landmark_count,
                    "face_detection_available": face_count > 0,
                    "landmarks_available": landmark_count > 0,
                    "geometry_available": geometry.get("status") != "NO_LANDMARKS",
                    "symmetry_available": symmetry.get("status") != "NO_LANDMARKS",
                    "displacement_available": (
                        displacement.get("status") != "NO_LANDMARKS"
                    ),
                    "texture_available": texture.get("status") != "NO_FACES",
                    "artifacts_available": artifacts.get("status") != "NO_FACES",
                },
            }
        )

    # -------------------------------------------------------------
    # Temporal AI analysis
    # -------------------------------------------------------------
    temporal_analysis = analyze_temporal_predictions(
        [
            {
                "fake_probability": (
                    item.get("classification", {}).get("fake_probability")
                )
            }
            for item in frame_results
        ]
    )

    # -------------------------------------------------------------
    # Video-level forensic coverage
    # -------------------------------------------------------------
    analyzed_count = len(frame_results)

    frames_with_faces = sum(
        1
        for item in frame_results
        if item["forensic_summary"]["face_count"] > 0
    )

    frames_with_landmarks = sum(
        1
        for item in frame_results
        if item["forensic_summary"]["total_landmarks"] > 0
    )

    frames_with_geometry = sum(
        1
        for item in frame_results
        if item["forensic_summary"]["geometry_available"]
    )

    frames_with_symmetry = sum(
        1
        for item in frame_results
        if item["forensic_summary"]["symmetry_available"]
    )

    frames_with_displacement = sum(
        1
        for item in frame_results
        if item["forensic_summary"]["displacement_available"]
    )

    frames_with_texture = sum(
        1
        for item in frame_results
        if item["forensic_summary"]["texture_available"]
    )

    frames_with_artifacts = sum(
        1
        for item in frame_results
        if item["forensic_summary"]["artifacts_available"]
    )

    def coverage(count: int) -> float:
        if analyzed_count == 0:
            return 0.0
        return round((count / analyzed_count) * 100.0, 2)

    video_forensics = {
        "frames_analyzed": analyzed_count,

        "frames_with_faces": frames_with_faces,
        "frames_with_landmarks": frames_with_landmarks,

        "frames_with_geometry": frames_with_geometry,
        "frames_with_symmetry": frames_with_symmetry,
        "frames_with_displacement": frames_with_displacement,
        "frames_with_texture": frames_with_texture,
        "frames_with_artifacts": frames_with_artifacts,

        "maximum_faces_in_frame": max(
            (
                item["forensic_summary"]["face_count"]
                for item in frame_results
            ),
            default=0,
        ),

        "maximum_landmarks_in_frame": max(
            (
                item["forensic_summary"]["total_landmarks"]
                for item in frame_results
            ),
            default=0,
        ),

        "face_detection_coverage": coverage(frames_with_faces),
        "landmark_coverage": coverage(frames_with_landmarks),

        "geometry_coverage": coverage(frames_with_geometry),
        "symmetry_coverage": coverage(frames_with_symmetry),
        "displacement_coverage": coverage(frames_with_displacement),
        "texture_coverage": coverage(frames_with_texture),
        "artifact_coverage": coverage(frames_with_artifacts),
    }

    # -------------------------------------------------------------
    # Representative Grad-CAM
    # -------------------------------------------------------------
    gradcam = {
        "status": "NOT_AVAILABLE",
    }

    if frame_results:
        representative = max(
            frame_results,
            key=lambda item: (
                item.get("classification", {}).get(
                    "fake_probability",
                    0.0,
                )
                if isinstance(
                    item.get("classification", {}).get(
                        "fake_probability"
                    ),
                    (int, float),
                )
                else 0.0
            ),
        )

        representative_path = Path(representative["image"])
        gradcam_path = output_dir / "gradcam_representative.jpg"

        try:
            gradcam_result = run_gradcam(
                image_path=representative_path,
                output_path=gradcam_path,
            )

            gradcam = {
                "status": "READY",
                "representative_frame": representative["index"],
                "representative_timestamp_seconds": (
                    representative["timestamp_seconds"]
                ),
                "image": str(gradcam_path),
                "result": gradcam_result,
            }
        except Exception as exc:
            gradcam = {
                "status": "ERROR",
                "error": str(exc),
                "representative_frame": representative["index"],
            }

    return {
        "status": "VIDEO_ANALYSIS_COMPLETED",

        "metadata": metadata,

        "sampled_frames": len(sampled_frames),

        "frames": frame_results,

        "video_forensics": video_forensics,

        "temporal_analysis": temporal_analysis,

        "gradcam": gradcam,
    }
