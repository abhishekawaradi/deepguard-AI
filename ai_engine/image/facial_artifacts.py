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


def _calculate_texture_metrics(
    gray: np.ndarray
) -> dict[str, Any]:
    """
    Calculate local texture and high-frequency
    measurements for a facial region.

    These are forensic evidence signals only.
    They do not establish whether an image is
    real, synthetic, or manipulated.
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


def _landmark_map(
    landmarks: list[dict]
) -> dict[int, dict]:
    return {
        int(point["index"]): point
        for point in landmarks
    }


def _point_to_pixel(
    point: dict,
    width: int,
    height: int
) -> tuple[int, int]:
    x = int(
        float(point["x"]) * width
    )

    y = int(
        float(point["y"]) * height
    )

    x = max(
        0,
        min(width - 1, x)
    )

    y = max(
        0,
        min(height - 1, y)
    )

    return x, y


def _crop_region(
    image: np.ndarray,
    center_x: int,
    center_y: int,
    width: int,
    height: int
) -> np.ndarray | None:

    image_height, image_width = (
        image.shape[:2]
    )

    x1 = max(
        0,
        center_x - width // 2
    )

    y1 = max(
        0,
        center_y - height // 2
    )

    x2 = min(
        image_width,
        center_x + width // 2
    )

    y2 = min(
        image_height,
        center_y + height // 2
    )

    if (
        x2 <= x1
        or y2 <= y1
    ):
        return None

    return image[
        y1:y2,
        x1:x2
    ]


def _analyze_region(
    image: np.ndarray,
    landmarks: dict[int, dict],
    indices: list[int],
    padding: float = 1.0
) -> dict[str, Any]:

    image_height, image_width = (
        image.shape[:2]
    )

    available_points = [
        landmarks[index]
        for index in indices
        if index in landmarks
    ]

    if len(available_points) < 2:
        return {
            "status": "INSUFFICIENT_LANDMARKS"
        }

    pixel_points = [
        _point_to_pixel(
            point,
            image_width,
            image_height
        )
        for point in available_points
    ]

    xs = [
        point[0]
        for point in pixel_points
    ]

    ys = [
        point[1]
        for point in pixel_points
    ]

    min_x = min(xs)
    max_x = max(xs)
    min_y = min(ys)
    max_y = max(ys)

    region_width = max(
        10,
        int(
            (max_x - min_x)
            * padding
        )
    )

    region_height = max(
        10,
        int(
            (max_y - min_y)
            * padding
        )
    )

    center_x = int(
        (min_x + max_x) / 2
    )

    center_y = int(
        (min_y + max_y) / 2
    )

    region = _crop_region(
        image,
        center_x,
        center_y,
        region_width,
        region_height
    )

    if region is None:
        return {
            "status": "INVALID_REGION"
        }

    gray = cv2.cvtColor(
        region,
        cv2.COLOR_BGR2GRAY
    )

    metrics = _calculate_texture_metrics(
        gray
    )

    return {
        "status": "READY",
        "center": {
            "x": center_x,
            "y": center_y
        },
        "region": {
            "width": int(
                region.shape[1]
            ),
            "height": int(
                region.shape[0]
            )
        },
        "metrics": metrics
    }


def _compare_regions(
    first: dict,
    second: dict
) -> dict[str, Any]:

    if (
        first.get("status") != "READY"
        or second.get("status") != "READY"
    ):
        return {
            "status": "UNAVAILABLE"
        }

    first_metrics = first.get(
        "metrics",
        {}
    )

    second_metrics = second.get(
        "metrics",
        {}
    )

    first_hf = first_metrics.get(
        "high_frequency_energy"
    )

    second_hf = second_metrics.get(
        "high_frequency_energy"
    )

    first_lap = first_metrics.get(
        "laplacian_variance"
    )

    second_lap = second_metrics.get(
        "laplacian_variance"
    )

    return {
        "status": "READY",
        "high_frequency_ratio": _safe_ratio(
            first_hf,
            second_hf
        ),
        "laplacian_ratio": _safe_ratio(
            first_lap,
            second_lap
        ),
        "high_frequency_difference": (
            round(
                abs(
                    first_hf - second_hf
                ),
                6
            )
            if (
                first_hf is not None
                and second_hf is not None
            )
            else None
        ),
        "laplacian_difference": (
            round(
                abs(
                    first_lap - second_lap
                ),
                6
            )
            if (
                first_lap is not None
                and second_lap is not None
            )
            else None
        )
    }


def analyze_eye_artifacts(
    image: np.ndarray,
    landmarks: dict[int, dict]
) -> dict[str, Any]:

    left_eye = _analyze_region(
        image,
        landmarks,
        [33, 133, 159, 145, 154, 155, 173],
        padding=2.5
    )

    right_eye = _analyze_region(
        image,
        landmarks,
        [362, 263, 386, 374, 380, 381, 398],
        padding=2.5
    )

    comparison = _compare_regions(
        left_eye,
        right_eye
    )

    return {
        "left_eye": left_eye,
        "right_eye": right_eye,
        "left_right_comparison": comparison,
        "interpretation": (
            "Eye-region measurements quantify local "
            "texture and high-frequency characteristics. "
            "Differences may arise from pose, lighting, "
            "expression, occlusion, compression, or "
            "image quality and are not independently "
            "indicative of manipulation."
        )
    }


def analyze_mouth_artifacts(
    image: np.ndarray,
    landmarks: dict[int, dict]
) -> dict[str, Any]:

    mouth = _analyze_region(
        image,
        landmarks,
        [
            61,
            291,
            13,
            14,
            78,
            308,
            82,
            87,
            312,
            317
        ],
        padding=2.5
    )

    return {
        "mouth_region": mouth,
        "interpretation": (
            "Mouth-region measurements quantify local "
            "texture and high-frequency characteristics "
            "around the lips and mouth. They are forensic "
            "evidence signals and can be affected by "
            "expression, lighting, pose, compression, "
            "and image resolution."
        )
    }


def analyze_teeth_artifacts(
    image: np.ndarray,
    landmarks: dict[int, dict]
) -> dict[str, Any]:

    required_indices = [
        13,
        14,
        78,
        308
    ]

    available = [
        index
        for index in required_indices
        if index in landmarks
    ]

    if len(available) < 2:
        return {
            "status": "INSUFFICIENT_LANDMARKS",
            "interpretation": (
                "Insufficient facial landmarks were "
                "available for teeth-region analysis."
            )
        }

    teeth_region = _analyze_region(
        image,
        landmarks,
        required_indices,
        padding=3.0
    )

    if teeth_region.get("status") != "READY":
        return {
            "status": teeth_region.get(
                "status"
            ),
            "interpretation": (
                "The teeth-region could not be "
                "reliably localized."
            )
        }

    region = teeth_region

    metrics = region.get(
        "metrics",
        {}
    )

    mean_intensity = metrics.get(
        "mean_intensity"
    )

    intensity_std = metrics.get(
        "intensity_std"
    )

    return {
        "status": "READY",
        "region": region,
        "brightness_signal": mean_intensity,
        "intensity_variation": intensity_std,
        "interpretation": (
            "Teeth-region measurements describe "
            "brightness and texture characteristics "
            "around the mouth. Teeth may be partially "
            "occluded or absent from the visible image, "
            "so these measurements are conditional "
            "evidence signals."
        )
    }


def analyze_hair_artifacts(
    image: np.ndarray,
    landmarks: dict[int, dict]
) -> dict[str, Any]:

    hair_indices = [
        10,
        338,
        297,
        332,
        284,
        251,
        389,
        356,
        454,
        234,
        127,
        162,
        21,
        54,
        103,
        67
    ]

    hair_region = _analyze_region(
        image,
        landmarks,
        hair_indices,
        padding=1.6
    )

    return {
        "status": hair_region.get(
            "status"
        ),
        "region": hair_region,
        "interpretation": (
            "The hair-region analysis measures local "
            "texture and high-frequency detail around "
            "the facial boundary. Hair visibility, "
            "hairstyle, background, lighting, and "
            "occlusion can strongly affect these signals."
        )
    }


def analyze_ear_artifacts(
    image: np.ndarray,
    landmarks: dict[int, dict]
) -> dict[str, Any]:

    left_ear_indices = [
        127,
        234,
        93,
        132,
        58
    ]

    right_ear_indices = [
        356,
        454,
        323,
        361,
        288
    ]

    left_ear = _analyze_region(
        image,
        landmarks,
        left_ear_indices,
        padding=2.0
    )

    right_ear = _analyze_region(
        image,
        landmarks,
        right_ear_indices,
        padding=2.0
    )

    comparison = _compare_regions(
        left_ear,
        right_ear
    )

    return {
        "left_ear": left_ear,
        "right_ear": right_ear,
        "left_right_comparison": comparison,
        "interpretation": (
            "Ear-region measurements quantify local "
            "texture characteristics where ear-related "
            "landmarks are visible. Pose, hair, cropping, "
            "occlusion, and image quality can affect "
            "these measurements."
        )
    }


def analyze_facial_artifacts(
    image_path: Path,
    face_results: dict[str, Any],
    landmark_results: dict[str, Any]
) -> dict[str, Any]:
    """
    Analyze localized facial regions for potential
    forensic artifacts.

    The module examines:

    - Eye-region texture
    - Mouth-region texture
    - Teeth-region characteristics
    - Hair-boundary texture
    - Ear-region texture

    All outputs are investigative evidence signals.
    They do not independently classify an image as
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

    detected_faces = face_results.get(
        "faces",
        []
    )

    landmark_faces = landmark_results.get(
        "faces",
        []
    )

    if not detected_faces:
        return {
            "status": "NO_FACE",
            "face_count": 0,
            "faces": [],
            "interpretation": (
                "No detected faces were available "
                "for facial artifact analysis."
            )
        }

    if not landmark_faces:
        return {
            "status": "NO_LANDMARKS",
            "face_count": 0,
            "faces": [],
            "interpretation": (
                "No facial landmarks were available "
                "for facial artifact analysis."
            )
        }

    analyzed_faces = []

    for index, landmark_face in enumerate(
        landmark_faces
    ):

        landmarks = landmark_face.get(
            "landmarks",
            []
        )

        if not landmarks:
            analyzed_faces.append({
                "face_id": landmark_face.get(
                    "face_id",
                    index + 1
                ),
                "status": "NO_LANDMARKS"
            })
            continue

        points = _landmark_map(
            landmarks
        )

        eye_results = analyze_eye_artifacts(
            image,
            points
        )

        mouth_results = analyze_mouth_artifacts(
            image,
            points
        )

        teeth_results = analyze_teeth_artifacts(
            image,
            points
        )

        hair_results = analyze_hair_artifacts(
            image,
            points
        )

        ear_results = analyze_ear_artifacts(
            image,
            points
        )

        analyzed_faces.append({

            "face_id": landmark_face.get(
                "face_id",
                index + 1
            ),

            "status": "READY",

            "eye_artifacts": eye_results,

            "mouth_artifacts": mouth_results,

            "teeth_artifacts": teeth_results,

            "hair_artifacts": hair_results,

            "ear_artifacts": ear_results

        })

    ready_count = sum(
        1
        for face in analyzed_faces
        if face.get("status") == "READY"
    )

    return {

        "status": "READY",

        "face_count": len(
            analyzed_faces
        ),

        "ready_face_count": ready_count,

        "faces": analyzed_faces,

        "interpretation": (
            "Localized facial artifact analysis provides "
            "texture, brightness, and high-frequency "
            "measurements for eye, mouth, teeth, hair, "
            "and ear-related regions. These are forensic "
            "evidence signals only. They may be influenced "
            "by pose, lighting, expression, occlusion, "
            "camera quality, compression, resolution, "
            "and natural facial variation. They should "
            "be interpreted together with other forensic "
            "evidence and do not independently establish "
            "whether an image is real, synthetic, or "
            "manipulated."
        )

    }