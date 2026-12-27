from pathlib import Path
from typing import Any

import cv2
import mediapipe as mp


def detect_faces(image_path: Path) -> dict[str, Any]:
    """
    Detect faces using MediaPipe Face Detector.

    This function provides forensic evidence only.
    It does not determine whether a face is real,
    synthetic, or manipulated.
    """

    image_path = Path(image_path)

    if not image_path.exists():
        raise FileNotFoundError(
            f"Image not found: {image_path}"
        )

    image = cv2.imread(str(image_path))

    if image is None:
        raise ValueError(
            "Unable to read image."
        )

    height, width = image.shape[:2]

    from mediapipe.tasks import python
    from mediapipe.tasks.python import vision

    model_path = (
        Path(__file__).resolve().parents[2]
        / "models"
        / "face_detector.tflite"
    )

    if not model_path.exists():
        return {
            "face_count": 0,
            "faces": [],
            "image_width": width,
            "image_height": height,
            "model_status": "MODEL_REQUIRED",
            "interpretation": (
                "Face detector model is unavailable."
            )
        }

    base_options = python.BaseOptions(
        model_asset_path=str(model_path)
    )

    options = vision.FaceDetectorOptions(
        base_options=base_options,
        min_detection_confidence=0.5
    )

    detector = vision.FaceDetector.create_from_options(
        options
    )

    rgb_image = cv2.cvtColor(
        image,
        cv2.COLOR_BGR2RGB
    )

    mp_image = mp.Image(
        image_format=mp.ImageFormat.SRGB,
        data=rgb_image
    )

    result = detector.detect(mp_image)

    faces = []

    for index, detection in enumerate(
        result.detections
    ):

        bounding_box = detection.bounding_box

        confidence = None

        if detection.categories:
            confidence = float(
                detection.categories[0].score
            )

        faces.append(
            {
                "face_id": index + 1,
                "bounding_box": {
                    "x": int(
                        bounding_box.origin_x
                    ),
                    "y": int(
                        bounding_box.origin_y
                    ),
                    "width": int(
                        bounding_box.width
                    ),
                    "height": int(
                        bounding_box.height
                    )
                },
                "detection_confidence": (
                    round(confidence, 4)
                    if confidence is not None
                    else None
                )
            }
        )

    return {
        "face_count": len(faces),
        "faces": faces,
        "image_width": width,
        "image_height": height,
        "model_status": "READY",
        "interpretation": (
            "Face detection is a forensic evidence "
            "signal. It does not by itself establish "
            "whether a face is real, synthetic, or "
            "manipulated."
        )
    }


def _create_landmarker():
    """
    Create the MediaPipe Face Landmarker.

    Lower confidence thresholds are used because the
    face detector has already identified the candidate
    face regions.
    """

    from mediapipe.tasks import python
    from mediapipe.tasks.python import vision

    model_path = (
        Path(__file__).resolve().parents[2]
        / "models"
        / "face_landmarker.task"
    )

    if not model_path.exists():
        return None, "MODEL_REQUIRED"

    base_options = python.BaseOptions(
        model_asset_path=str(model_path)
    )

    options = vision.FaceLandmarkerOptions(
        base_options=base_options,
        running_mode=vision.RunningMode.IMAGE,
        num_faces=1,
        min_face_detection_confidence=0.1,
        min_face_presence_confidence=0.1,
        min_tracking_confidence=0.1,
        output_face_blendshapes=False,
        output_facial_transformation_matrixes=False
    )

    landmarker = (
        vision.FaceLandmarker.create_from_options(
            options
        )
    )

    return landmarker, "READY"


def _landmark_face_crop(
    image,
    bounding_box,
    landmarker,
    scale_factor: float = 4.0,
    padding_factor: float = 1.25
):
    """
    Crop a detected face, enlarge it, run Face Landmarker,
    and convert the resulting landmarks back into normalized
    coordinates relative to the original image.

    Returns:
        list[dict] | None
    """

    image_height, image_width = image.shape[:2]

    x = int(bounding_box["x"])
    y = int(bounding_box["y"])
    width = int(bounding_box["width"])
    height = int(bounding_box["height"])

    if width <= 0 or height <= 0:
        return None

    # --------------------------------------------------
    # Expand the detector bounding box slightly.
    #
    # This gives the landmarker some surrounding facial
    # context instead of feeding it an extremely tight box.
    # --------------------------------------------------

    expanded_width = max(
        width,
        int(width * padding_factor)
    )

    expanded_height = max(
        height,
        int(height * padding_factor)
    )

    center_x = x + width / 2.0
    center_y = y + height / 2.0

    crop_x1 = int(
        round(
            center_x
            - expanded_width / 2.0
        )
    )

    crop_y1 = int(
        round(
            center_y
            - expanded_height / 2.0
        )
    )

    crop_x2 = crop_x1 + expanded_width
    crop_y2 = crop_y1 + expanded_height

    # --------------------------------------------------
    # Clamp crop to original image.
    # --------------------------------------------------

    crop_x1 = max(
        0,
        crop_x1
    )

    crop_y1 = max(
        0,
        crop_y1
    )

    crop_x2 = min(
        image_width,
        crop_x2
    )

    crop_y2 = min(
        image_height,
        crop_y2
    )

    if (
        crop_x2 <= crop_x1
        or crop_y2 <= crop_y1
    ):
        return None

    crop = image[
        crop_y1:crop_y2,
        crop_x1:crop_x2
    ]

    if crop.size == 0:
        return None

    original_crop_width = crop.shape[1]
    original_crop_height = crop.shape[0]

    # --------------------------------------------------
    # Enlarge the crop.
    # --------------------------------------------------

    enlarged_width = max(
        256,
        int(
            original_crop_width
            * scale_factor
        )
    )

    enlarged_height = max(
        256,
        int(
            original_crop_height
            * scale_factor
        )
    )

    enlarged = cv2.resize(
        crop,
        (
            enlarged_width,
            enlarged_height
        ),
        interpolation=cv2.INTER_CUBIC
    )

    # --------------------------------------------------
    # Convert BGR → RGB.
    # --------------------------------------------------

    rgb = cv2.cvtColor(
        enlarged,
        cv2.COLOR_BGR2RGB
    )

    mp_image = mp.Image(
        image_format=mp.ImageFormat.SRGB,
        data=rgb
    )

    # --------------------------------------------------
    # Run landmark detection.
    # --------------------------------------------------

    result = landmarker.detect(
        mp_image
    )

    if not result.face_landmarks:
        return None

    landmarks = result.face_landmarks[0]

    landmark_points = []

    for landmark_index, landmark in enumerate(
        landmarks
    ):

        # --------------------------------------------------
        # MediaPipe landmark coordinates are normalized
        # relative to the enlarged crop.
        #
        # Convert:
        #
        # normalized crop
        #       ↓
        # original crop pixel coordinate
        #       ↓
        # original image normalized coordinate
        # --------------------------------------------------

        crop_pixel_x = (
            float(landmark.x)
            * original_crop_width
        )

        crop_pixel_y = (
            float(landmark.y)
            * original_crop_height
        )

        original_pixel_x = (
            crop_x1
            + crop_pixel_x
        )

        original_pixel_y = (
            crop_y1
            + crop_pixel_y
        )

        normalized_x = (
            original_pixel_x
            / image_width
        )

        normalized_y = (
            original_pixel_y
            / image_height
        )

        # Keep coordinates safely inside the image.
        normalized_x = max(
            0.0,
            min(1.0, normalized_x)
        )

        normalized_y = max(
            0.0,
            min(1.0, normalized_y)
        )

        landmark_points.append(
            {
                "index": landmark_index,
                "x": round(
                    normalized_x,
                    6
                ),
                "y": round(
                    normalized_y,
                    6
                ),
                "z": round(
                    float(landmark.z),
                    6
                )
            }
        )

    return landmark_points


def extract_face_landmarks(
    image_path: Path
) -> dict[str, Any]:
    """
    Extract 478-point facial landmarks.

    Small detected faces are first cropped and enlarged
    before landmark detection. Landmark coordinates are
    then mapped back into normalized coordinates of the
    original image so downstream forensic modules remain
    compatible.
    """

    image_path = Path(image_path)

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

    height, width = image.shape[:2]

    # --------------------------------------------------
    # Detect faces first.
    # --------------------------------------------------

    face_results = detect_faces(
        image_path
    )

    detected_faces = face_results.get(
        "faces",
        []
    )

    if not detected_faces:
        return {
            "landmark_face_count": 0,
            "faces": [],
            "image_width": width,
            "image_height": height,
            "model_status": "READY",
            "interpretation": (
                "No faces were detected for landmark "
                "analysis."
            )
        }

    # --------------------------------------------------
    # Create landmark model.
    # --------------------------------------------------

    landmarker, model_status = (
        _create_landmarker()
    )

    if landmarker is None:
        return {
            "landmark_face_count": 0,
            "faces": [],
            "image_width": width,
            "image_height": height,
            "model_status": model_status,
            "interpretation": (
                "Face landmarker model is unavailable."
            )
        }

    faces = []

    # --------------------------------------------------
    # Process each detected face.
    # --------------------------------------------------

    for face in detected_faces:

        landmark_points = _landmark_face_crop(
            image=image,
            bounding_box=face[
                "bounding_box"
            ],
            landmarker=landmarker
        )

        if not landmark_points:
            continue

        faces.append(
            {
                "face_id": face.get(
                    "face_id"
                ),
                "landmark_count": len(
                    landmark_points
                ),
                "landmarks": landmark_points
            }
        )

    return {
        "landmark_face_count": len(
            faces
        ),
        "faces": faces,
        "image_width": width,
        "image_height": height,
        "model_status": "READY",
        "interpretation": (
            "Facial landmarks describe geometric "
            "features of detected faces. Small detected "
            "faces are enlarged before landmark extraction "
            "and the resulting coordinates are mapped "
            "back to the original image. These landmarks "
            "are forensic evidence signals and do not "
            "by themselves establish whether a face is "
            "real, synthetic, or manipulated."
        )
    }