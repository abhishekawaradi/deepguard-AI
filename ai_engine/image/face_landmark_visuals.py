from pathlib import Path

import cv2


def generate_face_landmark_visual(
    image_path: Path,
    landmark_results: dict,
    output_path: Path
) -> Path:
    """
    Generate a forensic visualization showing
    facial landmarks detected by MediaPipe.

    This visualization represents geometric evidence only.
    It does not establish whether a face is real,
    synthetic, or manipulated.
    """

    image = cv2.imread(str(image_path))

    if image is None:
        raise ValueError("Unable to read image.")

    height, width = image.shape[:2]

    faces = landmark_results.get("faces", [])

    for face in faces:

        landmarks = face.get(
            "landmarks",
            []
        )

        for landmark in landmarks:

            x = float(
                landmark.get("x", 0)
            )

            y = float(
                landmark.get("y", 0)
            )

            pixel_x = int(
                x * width
            )

            pixel_y = int(
                y * height
            )

            if (
                0 <= pixel_x < width
                and
                0 <= pixel_y < height
            ):

                cv2.circle(
                    image,
                    (pixel_x, pixel_y),
                    2,
                    (0, 255, 255),
                    -1
                )

    label = (
        f"FACIAL LANDMARKS: "
        f"{sum(len(face.get('landmarks', [])) for face in faces)}"
    )

    cv2.putText(
        image,
        label,
        (20, 40),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        (0, 255, 255),
        2,
        cv2.LINE_AA
    )

    cv2.imwrite(
        str(output_path),
        image
    )

    return output_path