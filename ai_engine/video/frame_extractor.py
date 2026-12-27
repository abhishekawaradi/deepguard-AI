from pathlib import Path
import cv2


def get_video_metadata(video_path):
    video_path = Path(video_path)

    cap = cv2.VideoCapture(str(video_path))

    if not cap.isOpened():
        raise RuntimeError("Unable to open video file.")

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)

    duration = frame_count / fps if fps > 0 else 0.0

    cap.release()

    return {
        "fps": round(fps, 3),
        "frame_count": frame_count,
        "width": width,
        "height": height,
        "duration_seconds": round(duration, 3),
    }


def extract_sample_frames(
    video_path,
    output_dir,
    max_frames=20,
):
    video_path = Path(video_path)
    output_dir = Path(output_dir)

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    cap = cv2.VideoCapture(str(video_path))

    if not cap.isOpened():
        raise RuntimeError("Unable to open video file.")

    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

    if frame_count <= 0:
        cap.release()
        raise RuntimeError("Video contains no readable frames.")

    sample_count = min(max_frames, frame_count)

    if sample_count == 1:
        frame_indices = [0]
    else:
        frame_indices = [
            round(
                i * (frame_count - 1) / (sample_count - 1)
            )
            for i in range(sample_count)
        ]

    results = []

    for index, frame_index in enumerate(frame_indices, start=1):

        cap.set(
            cv2.CAP_PROP_POS_FRAMES,
            frame_index,
        )

        success, frame = cap.read()

        if not success or frame is None:
            continue

        output_path = (
            output_dir /
            f"frame_{index:04d}.jpg"
        )

        written = cv2.imwrite(
            str(output_path),
            frame,
            [
                cv2.IMWRITE_JPEG_QUALITY,
                92,
            ],
        )

        if not written:
            continue

        fps = float(
            cap.get(cv2.CAP_PROP_FPS) or 0.0
        )

        timestamp = (
            frame_index / fps
            if fps > 0
            else 0.0
        )

        results.append(
            {
                "index": index,
                "frame_number": frame_index,
                "timestamp_seconds": round(
                    timestamp,
                    3,
                ),
                "path": str(output_path),
            }
        )

    cap.release()

    return results
