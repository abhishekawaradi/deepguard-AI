from typing import Any


def _get_point(
    points: dict[int, dict],
    index: int
) -> dict | None:
    """
    Safely retrieve a facial landmark.
    """

    return points.get(index)


def _midpoint(
    point_a: dict,
    point_b: dict
) -> tuple[float, float]:
    """
    Calculate the midpoint between two landmarks.
    """

    return (
        (
            float(point_a["x"])
            + float(point_b["x"])
        ) / 2.0,

        (
            float(point_a["y"])
            + float(point_b["y"])
        ) / 2.0
    )


def _horizontal_difference(
    point_a: dict,
    point_b: dict
) -> float:
    """
    Calculate absolute horizontal difference.
    """

    return abs(
        float(point_a["x"])
        - float(point_b["x"])
    )


def _vertical_difference(
    point_a: dict,
    point_b: dict
) -> float:
    """
    Calculate absolute vertical difference.
    """

    return abs(
        float(point_a["y"])
        - float(point_b["y"])
    )


def _symmetry_score(
    left_value: float,
    right_value: float
) -> float:
    """
    Calculate normalized similarity between
    left and right measurements.

    1.0 = identical
    0.0 = maximally different
    """

    denominator = max(
        abs(left_value),
        abs(right_value),
        1e-9
    )

    difference = abs(
        left_value - right_value
    )

    score = 1.0 - (
        difference / denominator
    )

    return round(
        max(0.0, min(1.0, score)),
        6
    )


def analyze_facial_symmetry(
    landmark_results: dict[str, Any]
) -> dict[str, Any]:
    """
    Analyze left/right facial landmark symmetry.

    This module produces normalized forensic evidence
    signals. It does not determine whether a face is
    real, synthetic, or manipulated.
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
                "for symmetry analysis."
            )
        }

    analyzed_faces = []

    for face in faces:

        landmarks = face.get(
            "landmarks",
            []
        )

        points = {
            int(point["index"]): point
            for point in landmarks
        }

        # --------------------------------------------------
        # Required landmarks
        # --------------------------------------------------

        required_indices = {

            # Eyes
            "left_eye_outer": 33,
            "left_eye_inner": 133,
            "right_eye_inner": 362,
            "right_eye_outer": 263,

            # Eyebrows
            "left_eyebrow": 70,
            "right_eyebrow": 300,

            # Nose
            "nose_tip": 1,
            "nose_center": 168,

            # Mouth
            "mouth_left": 61,
            "mouth_right": 291,

            # Face
            "left_face": 234,
            "right_face": 454,

            # Chin
            "chin": 152
        }

        missing = [
            name
            for name, index
            in required_indices.items()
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

        # --------------------------------------------------
        # Extract points
        # --------------------------------------------------

        left_eye_outer = _get_point(
            points,
            33
        )

        left_eye_inner = _get_point(
            points,
            133
        )

        right_eye_inner = _get_point(
            points,
            362
        )

        right_eye_outer = _get_point(
            points,
            263
        )

        left_eyebrow = _get_point(
            points,
            70
        )

        right_eyebrow = _get_point(
            points,
            300
        )

        nose_tip = _get_point(
            points,
            1
        )

        nose_center = _get_point(
            points,
            168
        )

        mouth_left = _get_point(
            points,
            61
        )

        mouth_right = _get_point(
            points,
            291
        )

        left_face = _get_point(
            points,
            234
        )

        right_face = _get_point(
            points,
            454
        )

        chin = _get_point(
            points,
            152
        )

        # --------------------------------------------------
        # Facial centerline
        # --------------------------------------------------

        face_center_x = (
            float(left_face["x"])
            + float(right_face["x"])
        ) / 2.0

        # --------------------------------------------------
        # Eye measurements
        # --------------------------------------------------

        left_eye_width = (
            _horizontal_difference(
                left_eye_outer,
                left_eye_inner
            )
        )

        right_eye_width = (
            _horizontal_difference(
                right_eye_inner,
                right_eye_outer
            )
        )

        eye_width_symmetry = (
            _symmetry_score(
                left_eye_width,
                right_eye_width
            )
        )

        # Eye vertical alignment
        left_eye_y = (
            float(left_eye_outer["y"])
            + float(left_eye_inner["y"])
        ) / 2.0

        right_eye_y = (
            float(right_eye_inner["y"])
            + float(right_eye_outer["y"])
        ) / 2.0

        eye_vertical_difference = abs(
            left_eye_y
            - right_eye_y
        )

        # --------------------------------------------------
        # Eyebrow measurements
        # --------------------------------------------------

        left_eyebrow_distance = abs(
            float(left_eyebrow["y"])
            - left_eye_y
        )

        right_eyebrow_distance = abs(
            float(right_eyebrow["y"])
            - right_eye_y
        )

        eyebrow_eye_symmetry = (
            _symmetry_score(
                left_eyebrow_distance,
                right_eyebrow_distance
            )
        )

        # --------------------------------------------------
        # Mouth measurements
        # --------------------------------------------------

        left_mouth_distance = abs(
            float(mouth_left["x"])
            - face_center_x
        )

        right_mouth_distance = abs(
            float(mouth_right["x"])
            - face_center_x
        )

        mouth_horizontal_symmetry = (
            _symmetry_score(
                left_mouth_distance,
                right_mouth_distance
            )
        )

        mouth_vertical_difference = abs(
            float(mouth_left["y"])
            - float(mouth_right["y"])
        )

        # --------------------------------------------------
        # Nose alignment
        # --------------------------------------------------

        nose_center_offset = abs(
            float(nose_tip["x"])
            - face_center_x
        )

        # --------------------------------------------------
        # Face-side distances
        # --------------------------------------------------

        left_face_width = abs(
            face_center_x
            - float(left_face["x"])
        )

        right_face_width = abs(
            float(right_face["x"])
            - face_center_x
        )

        face_width_symmetry = (
            _symmetry_score(
                left_face_width,
                right_face_width
            )
        )

        # --------------------------------------------------
        # Overall symmetry
        # --------------------------------------------------

        symmetry_components = [

            eye_width_symmetry,

            eyebrow_eye_symmetry,

            mouth_horizontal_symmetry,

            face_width_symmetry

        ]

        overall_symmetry = (
            sum(symmetry_components)
            /
            len(symmetry_components)
        )

        # --------------------------------------------------
        # Landmark anomaly indicators
        # --------------------------------------------------

        anomaly_features = {

            "eye_vertical_difference":
                round(
                    eye_vertical_difference,
                    6
                ),

            "mouth_vertical_difference":
                round(
                    mouth_vertical_difference,
                    6
                ),

            "nose_center_offset":
                round(
                    nose_center_offset,
                    6
                ),

            "left_face_width":
                round(
                    left_face_width,
                    6
                ),

            "right_face_width":
                round(
                    right_face_width,
                    6
                )

        }

        # --------------------------------------------------
        # Symmetry measurements
        # --------------------------------------------------

        symmetry = {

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

            "eye_width_symmetry":
                eye_width_symmetry,

            "eye_vertical_difference":
                round(
                    eye_vertical_difference,
                    6
                ),

            "left_eyebrow_eye_distance":
                round(
                    left_eyebrow_distance,
                    6
                ),

            "right_eyebrow_eye_distance":
                round(
                    right_eyebrow_distance,
                    6
                ),

            "eyebrow_eye_symmetry":
                eyebrow_eye_symmetry,

            "mouth_horizontal_symmetry":
                mouth_horizontal_symmetry,

            "mouth_vertical_difference":
                round(
                    mouth_vertical_difference,
                    6
                ),

            "nose_center_offset":
                round(
                    nose_center_offset,
                    6
                ),

            "face_width_symmetry":
                face_width_symmetry,

            "overall_symmetry_score":
                round(
                    overall_symmetry,
                    6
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

            "symmetry": symmetry,

            "anomaly_features":
                anomaly_features

        })

    return {

        "status": "READY",

        "face_count": len(
            analyzed_faces
        ),

        "faces": analyzed_faces,

        "interpretation": (
            "Facial symmetry and landmark "
            "measurements are normalized forensic "
            "evidence signals. Natural faces are "
            "not perfectly symmetric, and these "
            "measurements do not by themselves "
            "establish whether an image is real, "
            "synthetic, or manipulated."
        )

    }