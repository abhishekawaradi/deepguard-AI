from pathlib import Path

import cv2


def generate_face_detection_visual(
    image_path: Path,
    face_results: dict,
    output_path: Path
) -> Path:
    """
    Generate an annotated forensic image showing
    detected face bounding boxes and confidence.

    This visualization is evidence only and does not
    indicate whether a face is real or manipulated.
    """

    image = cv2.imread(str(image_path))

    if image is None:
        raise ValueError("Unable to read image.")

    faces = face_results.get("faces", [])

    for face in faces:

        bbox = face.get("bounding_box", {})

        x = int(bbox.get("x", 0))
        y = int(bbox.get("y", 0))
        width = int(bbox.get("width", 0))
        height = int(bbox.get("height", 0))

        x2 = x + width
        y2 = y + height

        cv2.rectangle(
            image,
            (x, y),
            (x2, y2),
            (0, 255, 0),
            3
        )

        confidence = face.get(
            "detection_confidence"
        )

        if confidence is not None:
            confidence_text = (
                f"{confidence * 100:.2f}%"
            )
        else:
            confidence_text = "N/A"

        label = (
            f"FACE {face.get('face_id', '?')} "
            f"| CONFIDENCE {confidence_text}"
        )

        text_y = max(
            30,
            y - 10
        )

        cv2.putText(
            image,
            label,
            (x, text_y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (0, 255, 0),
            2,
            cv2.LINE_AA
        )

    cv2.imwrite(
        str(output_path),
        image
    )

    return output_path