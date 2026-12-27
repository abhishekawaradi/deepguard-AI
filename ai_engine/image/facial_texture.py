from pathlib import Path
from typing import Any

import cv2
import numpy as np


def _safe_ratio(
    numerator: float,
    denominator: float
):
    if denominator <= 1e-9:
        return None

    return round(
        numerator / denominator,
        6
    )


def _calculate_region_metrics(
    gray: np.ndarray
) -> dict[str, Any]:
    """
    Calculate texture statistics for an image region.

    These measurements are forensic evidence signals.
    They do not establish whether an image is real,
    synthetic, or manipulated.
    """

    if gray.size == 0:
        return {
            "mean_intensity": None,
            "intensity_std": None,
            "laplacian_variance": None,
            "high_frequency_energy": None
        }

    gray_float = gray.astype(
        np.float32
    )

    mean_intensity = float(
        np.mean(gray_float)
    )

    intensity_std = float(
        np.std(gray_float)
    )

    laplacian = cv2.Laplacian(
        gray,
        cv2.CV_64F
    )

    laplacian_variance = float(
        laplacian.var()
    )

    blurred = cv2.GaussianBlur(
        gray,
        (5, 5),
        0
    )

    high_frequency = (
        gray_float
        - blurred.astype(np.float32)
    )

    high_frequency_energy = float(
        np.mean(
            np.abs(
                high_frequency
            )
        )
    )

    return {
        "mean_intensity": round(
            mean_intensity,
            4
        ),
        "intensity_std": round(
            intensity_std,
            4
        ),
        "laplacian_variance": round(
            laplacian_variance,
            4
        ),
        "high_frequency_energy": round(
            high_frequency_energy,
            4
        )
    }


def _crop_face_region(
    image: np.ndarray,
    face: dict
) -> np.ndarray | None:
    """
    Crop the detected face region.
    """

    bbox = face.get(
        "bounding_box",
        {}
    )

    x = int(
        bbox.get("x", 0)
    )

    y = int(
        bbox.get("y", 0)
    )

    width = int(
        bbox.get("width", 0)
    )

    height = int(
        bbox.get("height", 0)
    )

    image_height, image_width = (
        image.shape[:2]
    )

    x1 = max(
        0,
        x
    )

    y1 = max(
        0,
        y
    )

    x2 = min(
        image_width,
        x + width
    )

    y2 = min(
        image_height,
        y + height
    )

    if x2 <= x1 or y2 <= y1:
        return None

    return image[
        y1:y2,
        x1:x2
    ]


def _calculate_boundary_difference(
    image: np.ndarray,
    face: dict
) -> dict[str, Any]:
    """
    Compare texture statistics inside the face
    against a surrounding boundary region.

    This is an investigative signal only.
    """

    bbox = face.get(
        "bounding_box",
        {}
    )

    x = int(
        bbox.get("x", 0)
    )

    y = int(
        bbox.get("y", 0)
    )

    width = int(
        bbox.get("width", 0)
    )

    height = int(
        bbox.get("height", 0)
    )

    image_height, image_width = (
        image.shape[:2]
    )

    face_x1 = max(
        0,
        x
    )

    face_y1 = max(
        0,
        y
    )

    face_x2 = min(
        image_width,
        x + width
    )

    face_y2 = min(
        image_height,
        y + height
    )

    if (
        face_x2 <= face_x1
        or face_y2 <= face_y1
    ):
        return {
            "status": "INVALID_FACE_REGION"
        }

    padding = max(
        10,
        int(
            min(width, height)
            * 0.15
        )
    )

    outer_x1 = max(
        0,
        face_x1 - padding
    )

    outer_y1 = max(
        0,
        face_y1 - padding
    )

    outer_x2 = min(
        image_width,
        face_x2 + padding
    )

    outer_y2 = min(
        image_height,
        face_y2 + padding
    )

    outer_region = image[
        outer_y1:outer_y2,
        outer_x1:outer_x2
    ]

    face_region = image[
        face_y1:face_y2,
        face_x1:face_x2
    ]

    if (
        face_region.size == 0
        or outer_region.size == 0
    ):
        return {
            "status": "INVALID_REGION"
        }

    face_gray = cv2.cvtColor(
        face_region,
        cv2.COLOR_BGR2GRAY
    )

    outer_gray = cv2.cvtColor(
        outer_region,
        cv2.COLOR_BGR2GRAY
    )

    face_metrics = _calculate_region_metrics(
        face_gray
    )

    outer_metrics = _calculate_region_metrics(
        outer_gray
    )

    face_texture = face_metrics[
        "high_frequency_energy"
    ]

    outer_texture = outer_metrics[
        "high_frequency_energy"
    ]

    face_laplacian = face_metrics[
        "laplacian_variance"
    ]

    outer_laplacian = outer_metrics[
        "laplacian_variance"
    ]

    return {

        "status": "READY",

        "face_texture": face_texture,

        "surrounding_texture":
            outer_texture,

        "texture_ratio":
            _safe_ratio(
                face_texture,
                outer_texture
            ),

        "face_laplacian_variance":
            face_laplacian,

        "surrounding_laplacian_variance":
            outer_laplacian,

        "laplacian_ratio":
            _safe_ratio(
                face_laplacian,
                outer_laplacian
            )

    }


def analyze_facial_texture(
    image_path: Path,
    face_results: dict[str, Any]
) -> dict[str, Any]:
    """
    Analyze texture and high-frequency characteristics
    of detected face regions.

    The output consists of forensic evidence signals.
    It does not independently classify an image as
    real, synthetic, or manipulated.
    """

    image_path = Path(
        image_path
    )

    if not image_path.exists():
        raise FileNotFoundError(
            f"Image not found: {image_path}"
        )

    image = cv2.imread(
        str(image_path)
    )

    if image is None:
        raise ValueError(
            "Unable to read image."
        )

    faces = face_results.get(
        "faces",
        []
    )

    if not faces:

        return {

            "status": "NO_FACE",

            "face_count": 0,

            "faces": [],

            "interpretation": (
                "No detected face regions were "
                "available for facial texture analysis."
            )

        }

    analyzed_faces = []

    for face in faces:

        face_region = _crop_face_region(
            image,
            face
        )

        if face_region is None:

            analyzed_faces.append({

                "face_id": face.get(
                    "face_id"
                ),

                "status":
                    "INVALID_FACE_REGION"

            })

            continue

        gray_face = cv2.cvtColor(
            face_region,
            cv2.COLOR_BGR2GRAY
        )

        metrics = _calculate_region_metrics(
            gray_face
        )

        boundary = (
            _calculate_boundary_difference(
                image,
                face
            )
        )

        analyzed_faces.append({

            "face_id": face.get(
                "face_id"
            ),

            "status": "READY",

            "region": {

                "width": int(
                    face_region.shape[1]
                ),

                "height": int(
                    face_region.shape[0]
                )

            },

            "texture_metrics": metrics,

            "boundary_comparison":
                boundary

        })

    # --------------------------------------------------
    # Aggregate statistics
    # --------------------------------------------------

    ready_faces = [
        face
        for face in analyzed_faces
        if face.get("status") == "READY"
    ]

    texture_values = [
        face[
            "texture_metrics"
        ][
            "high_frequency_energy"
        ]

        for face in ready_faces

        if face[
            "texture_metrics"
        ].get(
            "high_frequency_energy"
        ) is not None
    ]

    laplacian_values = [
        face[
            "texture_metrics"
        ][
            "laplacian_variance"
        ]

        for face in ready_faces

        if face[
            "texture_metrics"
        ].get(
            "laplacian_variance"
        ) is not None
    ]

    average_texture = (
        float(
            np.mean(
                texture_values
            )
        )
        if texture_values
        else None
    )

    average_laplacian = (
        float(
            np.mean(
                laplacian_values
            )
        )
        if laplacian_values
        else None
    )

    return {

        "status": "READY",

        "face_count": len(
            analyzed_faces
        ),

        "faces": analyzed_faces,

        "aggregate": {

            "average_high_frequency_energy":
                (
                    round(
                        average_texture,
                        4
                    )
                    if average_texture is not None
                    else None
                ),

            "average_laplacian_variance":
                (
                    round(
                        average_laplacian,
                        4
                    )
                    if average_laplacian is not None
                    else None
                )

        },

        "interpretation": (
            "Facial texture measurements quantify "
            "local intensity variation, high-frequency "
            "detail, and texture differences between "
            "detected face regions and surrounding "
            "image regions. These are forensic evidence "
            "signals only. They can be affected by "
            "lighting, camera quality, compression, "
            "skin appearance, image resolution, and "
            "other acquisition conditions."
        )

    }