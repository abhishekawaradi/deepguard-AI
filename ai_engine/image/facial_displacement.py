from typing import Any
import math


def _distance(
    point_a: dict,
    point_b: dict
) -> float:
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


def _midpoint(
    point_a: dict,
    point_b: dict
) -> tuple[float, float]:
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


def analyze_landmark_displacement(
    landmark_results: dict[str, Any]
) -> dict[str, Any]:
    """
    Analyze normalized facial landmark displacement.

    Measurements are forensic evidence signals.
    They do not establish whether an image is real,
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
                "for displacement analysis."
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

        required = {
            "left_face": 234,
            "right_face": 454,
            "left_eye_outer": 33,
            "left_eye_inner": 133,
            "right_eye_inner": 362,
            "right_eye_outer": 263,
            "left_eyebrow": 70,
            "right_eyebrow": 300,
            "nose_tip": 1,
            "nose_center": 168,
            "mouth_left": 61,
            "mouth_right": 291,
            "chin": 152,
            "forehead": 10
        }

        missing = [
            name
            for name, index
            in required.items()
            if index not in points
        ]

        if missing:

            analyzed_faces.append({
                "face_id": face.get("face_id"),
                "status": "INSUFFICIENT_LANDMARKS",
                "missing_landmarks": missing
            })

            continue

        # --------------------------------------------------
        # Face reference geometry
        # --------------------------------------------------

        left_face = points[234]
        right_face = points[454]
        forehead = points[10]
        chin = points[152]

        face_center_x = (
            float(left_face["x"])
            + float(right_face["x"])
        ) / 2.0

        face_width = _distance(
            left_face,
            right_face
        )

        face_height = _distance(
            forehead,
            chin
        )

        if face_width <= 1e-9:
            analyzed_faces.append({
                "face_id": face.get("face_id"),
                "status": "INVALID_REFERENCE_GEOMETRY"
            })
            continue

        # --------------------------------------------------
        # Eye alignment
        # --------------------------------------------------

        left_eye_center = _midpoint(
            points[33],
            points[133]
        )

        right_eye_center = _midpoint(
            points[362],
            points[263]
        )

        eye_center_y_difference = abs(
            left_eye_center[1]
            - right_eye_center[1]
        )

        eye_center_x_distance = abs(
            right_eye_center[0]
            - left_eye_center[0]
        )

        eye_alignment_ratio = _safe_ratio(
            eye_center_y_difference,
            face_height
        )

        # --------------------------------------------------
        # Eyebrow alignment
        # --------------------------------------------------

        eyebrow_y_difference = abs(
            float(points[70]["y"])
            - float(points[300]["y"])
        )

        eyebrow_alignment_ratio = _safe_ratio(
            eyebrow_y_difference,
            face_height
        )

        # --------------------------------------------------
        # Nose center displacement
        # --------------------------------------------------

        nose_tip_offset = abs(
            float(points[1]["x"])
            - face_center_x
        )

        nose_center_offset = abs(
            float(points[168]["x"])
            - face_center_x
        )

        nose_tip_displacement_ratio = _safe_ratio(
            nose_tip_offset,
            face_width
        )

        nose_center_displacement_ratio = _safe_ratio(
            nose_center_offset,
            face_width
        )

        # --------------------------------------------------
        # Mouth alignment
        # --------------------------------------------------

        mouth_center = _midpoint(
            points[61],
            points[291]
        )

        mouth_center_offset = abs(
            mouth_center[0]
            - face_center_x
        )

        mouth_vertical_difference = abs(
            float(points[61]["y"])
            - float(points[291]["y"])
        )

        mouth_center_displacement_ratio = _safe_ratio(
            mouth_center_offset,
            face_width
        )

        mouth_vertical_displacement_ratio = _safe_ratio(
            mouth_vertical_difference,
            face_height
        )

        # --------------------------------------------------
        # Facial centerline displacement
        # --------------------------------------------------

        forehead_offset = abs(
            float(forehead["x"])
            - face_center_x
        )

        chin_offset = abs(
            float(chin["x"])
            - face_center_x
        )

        forehead_displacement_ratio = _safe_ratio(
            forehead_offset,
            face_width
        )

        chin_displacement_ratio = _safe_ratio(
            chin_offset,
            face_width
        )

        # --------------------------------------------------
        # Composite displacement indicators
        # --------------------------------------------------

        displacement_values = [
            value
            for value in [
                eye_alignment_ratio,
                eyebrow_alignment_ratio,
                nose_tip_displacement_ratio,
                mouth_center_displacement_ratio,
                forehead_displacement_ratio,
                chin_displacement_ratio
            ]
            if value is not None
        ]

        if displacement_values:

            mean_displacement = (
                sum(displacement_values)
                /
                len(displacement_values)
            )

            maximum_displacement = max(
                displacement_values
            )

        else:

            mean_displacement = None
            maximum_displacement = None

        # --------------------------------------------------
        # Results
        # --------------------------------------------------

        analyzed_faces.append({

            "face_id": face.get(
                "face_id"
            ),

            "status": "READY",

            "landmark_count": len(
                landmarks
            ),

            "reference_geometry": {

                "face_width":
                    round(
                        face_width,
                        6
                    ),

                "face_height":
                    round(
                        face_height,
                        6
                    ),

                "face_center_x":
                    round(
                        face_center_x,
                        6
                    )
            },

            "eye_alignment": {

                "left_eye_center":
                    {
                        "x": round(
                            left_eye_center[0],
                            6
                        ),
                        "y": round(
                            left_eye_center[1],
                            6
                        )
                    },

                "right_eye_center":
                    {
                        "x": round(
                            right_eye_center[0],
                            6
                        ),
                        "y": round(
                            right_eye_center[1],
                            6
                        )
                    },

                "vertical_difference":
                    round(
                        eye_center_y_difference,
                        6
                    ),

                "normalized_displacement":
                    eye_alignment_ratio
            },

            "eyebrow_alignment": {

                "vertical_difference":
                    round(
                        eyebrow_y_difference,
                        6
                    ),

                "normalized_displacement":
                    eyebrow_alignment_ratio
            },

            "nose_alignment": {

                "nose_tip_offset":
                    round(
                        nose_tip_offset,
                        6
                    ),

                "nose_center_offset":
                    round(
                        nose_center_offset,
                        6
                    ),

                "nose_tip_normalized":
                    nose_tip_displacement_ratio,

                "nose_center_normalized":
                    nose_center_displacement_ratio
            },

            "mouth_alignment": {

                "mouth_center_offset":
                    round(
                        mouth_center_offset,
                        6
                    ),

                "vertical_difference":
                    round(
                        mouth_vertical_difference,
                        6
                    ),

                "center_normalized":
                    mouth_center_displacement_ratio,

                "vertical_normalized":
                    mouth_vertical_displacement_ratio
            },

            "facial_centerline": {

                "forehead_offset":
                    round(
                        forehead_offset,
                        6
                    ),

                "chin_offset":
                    round(
                        chin_offset,
                        6
                    ),

                "forehead_normalized":
                    forehead_displacement_ratio,

                "chin_normalized":
                    chin_displacement_ratio
            },

            "composite": {

                "mean_normalized_displacement":
                    (
                        round(
                            mean_displacement,
                            6
                        )
                        if mean_displacement is not None
                        else None
                    ),

                "maximum_normalized_displacement":
                    (
                        round(
                            maximum_displacement,
                            6
                        )
                        if maximum_displacement is not None
                        else None
                    )
            }

        })

    return {

        "status": "READY",

        "face_count": len(
            analyzed_faces
        ),

        "faces": analyzed_faces,

        "interpretation": (
            "Facial landmark displacement "
            "measurements quantify geometric "
            "alignment relative to normalized "
            "facial reference dimensions. "
            "They are forensic evidence signals "
            "and do not independently establish "
            "whether an image is real, synthetic, "
            "or manipulated."
        )
    }