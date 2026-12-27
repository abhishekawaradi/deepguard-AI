from typing import Any
import math


def _distance(
    point_a: dict,
    point_b: dict
) -> float:
    """
    Calculate normalized 2D Euclidean distance
    between two facial landmarks.
    """

    dx = (
        float(point_a["x"])
        - float(point_b["x"])
    )

    dy = (
        float(point_a["y"])
        - float(point_b["y"])
    )

    return math.sqrt(
        dx * dx + dy * dy
    )


def _landmark_map(
    landmarks: list[dict]
) -> dict[int, dict]:
    """
    Convert landmark list into an index lookup.
    """

    return {
        int(point["index"]): point
        for point in landmarks
    }


def _safe_ratio(
    numerator: float,
    denominator: float
):
    """
    Safely calculate a ratio.
    """

    if denominator <= 1e-9:
        return None

    return round(
        numerator / denominator,
        6
    )


def analyze_facial_geometry(
    landmark_results: dict[str, Any]
) -> dict[str, Any]:
    """
    Calculate normalized facial geometry measurements.

    These measurements are forensic evidence signals.
    They do not establish whether a face is real,
    synthetic, or manipulated.
    """

    faces = landmark_results.get(
        "faces",
        []
    )

    if not faces:

        return {
            "status": "NO_FACE",
            "face_count": 0,
            "faces": [],
            "interpretation": (
                "No facial landmarks were available "
                "for geometric analysis."
            )
        }

    analyzed_faces = []

    for face in faces:

        landmarks = face.get(
            "landmarks",
            []
        )

        points = _landmark_map(
            landmarks
        )

        if not points:
            continue

        # --------------------------------------------------
        # Stable facial landmark references
        # --------------------------------------------------

        measurement_indices = {

            # Eyes
            "left_eye_outer": 33,
            "left_eye_inner": 133,
            "right_eye_inner": 362,
            "right_eye_outer": 263,

            # Nose
            "nose_tip": 1,

            # Mouth outer corners
            "mouth_left": 61,
            "mouth_right": 291,

            # More stable mouth vertical references
            "mouth_upper": 13,
            "mouth_lower": 14,

            # Additional mouth contour points
            "mouth_upper_left": 82,
            "mouth_upper_right": 312,
            "mouth_lower_left": 87,
            "mouth_lower_right": 317,

            # Face
            "chin": 152,
            "forehead": 10,
            "left_face": 234,
            "right_face": 454
        }

        missing = [
            name
            for name, index
            in measurement_indices.items()
            if index not in points
        ]

        if missing:

            analyzed_faces.append({
                "face_id": face.get(
                    "face_id"
                ),
                "status": "INSUFFICIENT_LANDMARKS",
                "missing_landmarks": missing
            })

            continue

        p = points

        # --------------------------------------------------
        # Face dimensions
        # --------------------------------------------------

        face_width = _distance(
            p[234],
            p[454]
        )

        face_height = _distance(
            p[10],
            p[152]
        )

        # --------------------------------------------------
        # Eye geometry
        # --------------------------------------------------

        eye_distance = _distance(
            p[133],
            p[362]
        )

        left_eye_width = _distance(
            p[33],
            p[133]
        )

        right_eye_width = _distance(
            p[362],
            p[263]
        )

        # --------------------------------------------------
        # Mouth geometry
        # --------------------------------------------------

        mouth_width = _distance(
            p[61],
            p[291]
        )

        # Original lip-center measurement
        lip_center_height = _distance(
            p[13],
            p[14]
        )

        # Upper contour width
        upper_mouth_height_left = _distance(
            p[82],
            p[87]
        )

        upper_mouth_height_right = _distance(
            p[312],
            p[317]
        )

        # Use the larger contour-based measurement.
        # This avoids relying exclusively on the tiny
        # upper/lower lip-center separation.
        mouth_height = max(
            lip_center_height,
            upper_mouth_height_left,
            upper_mouth_height_right
        )

        # --------------------------------------------------
        # Nose / mouth / chin geometry
        # --------------------------------------------------

        nose_to_mouth = _distance(
            p[1],
            p[13]
        )

        nose_to_chin = _distance(
            p[1],
            p[152]
        )

        eye_to_mouth = _distance(
            p[133],
            p[13]
        )

        # --------------------------------------------------
        # Additional symmetry measurements
        # --------------------------------------------------

        eye_width_difference = abs(
            left_eye_width
            - right_eye_width
        )

        eye_width_symmetry = (
            1
            - (
                eye_width_difference
                /
                max(
                    left_eye_width,
                    right_eye_width,
                    1e-9
                )
            )
        )

        # --------------------------------------------------
        # Geometry feature vector
        # --------------------------------------------------

        geometry = {

            "face_width": round(
                face_width,
                6
            ),

            "face_height": round(
                face_height,
                6
            ),

            "face_aspect_ratio":
                _safe_ratio(
                    face_width,
                    face_height
                ),

            "inter_eye_distance":
                round(
                    eye_distance,
                    6
                ),

            "left_eye_width":
                round(
                    left_eye_width,
                    6
                ),

            "right_eye_width":
                round(
                    right_eye_width,
                    6
                ),

            "eye_width_ratio":
                _safe_ratio(
                    left_eye_width,
                    right_eye_width
                ),

            "eye_width_difference":
                round(
                    eye_width_difference,
                    6
                ),

            "eye_width_symmetry":
                round(
                    eye_width_symmetry,
                    6
                ),

            "mouth_width":
                round(
                    mouth_width,
                    6
                ),

            "mouth_height":
                round(
                    mouth_height,
                    6
                ),

            "mouth_aspect_ratio":
                _safe_ratio(
                    mouth_width,
                    mouth_height
                ),

            "lip_center_height":
                round(
                    lip_center_height,
                    6
                ),

            "nose_to_mouth_distance":
                round(
                    nose_to_mouth,
                    6
                ),

            "nose_to_chin_distance":
                round(
                    nose_to_chin,
                    6
                ),

            "eye_to_mouth_distance":
                round(
                    eye_to_mouth,
                    6
                ),

            "eye_distance_to_face_width":
                _safe_ratio(
                    eye_distance,
                    face_width
                ),

            "mouth_width_to_face_width":
                _safe_ratio(
                    mouth_width,
                    face_width
                ),

            "mouth_height_to_face_height":
                _safe_ratio(
                    mouth_height,
                    face_height
                ),

            "nose_to_mouth_to_face_height":
                _safe_ratio(
                    nose_to_mouth,
                    face_height
                ),

            "nose_to_chin_to_face_height":
                _safe_ratio(
                    nose_to_chin,
                    face_height
                ),

            "eye_to_mouth_to_face_height":
                _safe_ratio(
                    eye_to_mouth,
                    face_height
                )
        }

        analyzed_faces.append({

            "face_id": face.get(
                "face_id"
            ),

            "status": "READY",

            "landmark_count": len(
                landmarks
            ),

            "geometry": geometry

        })

    return {

        "status": "READY",

        "face_count": len(
            analyzed_faces
        ),

        "faces": analyzed_faces,

        "interpretation": (
            "Facial geometry measurements are "
            "normalized forensic evidence signals. "
            "They should be interpreted together "
            "with other forensic evidence and do "
            "not by themselves establish whether "
            "an image is real, synthetic, or "
            "manipulated."
        )
    }