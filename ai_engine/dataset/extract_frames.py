from pathlib import Path
import cv2


PROJECT_ROOT = Path(__file__).resolve().parents[2]

REAL_VIDEO_DIR = (
    PROJECT_ROOT
    / "datasets"
    / "faceforensics_raw"
    / "original_sequences"
    / "youtube"
    / "c40"
    / "videos"
)

FAKE_VIDEO_DIR = (
    PROJECT_ROOT
    / "datasets"
    / "faceforensics_raw"
    / "manipulated_sequences"
    / "Deepfakes"
    / "c40"
    / "videos"
)

REAL_OUTPUT_DIR = (
    PROJECT_ROOT
    / "datasets"
    / "image"
    / "real"
)

FAKE_OUTPUT_DIR = (
    PROJECT_ROOT
    / "datasets"
    / "image"
    / "fake"
)

FRAMES_PER_VIDEO = 5


def extract_frames_from_video(
    video_path: Path,
    output_dir: Path,
    label: str
) -> int:

    output_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    video_id = video_path.stem

    capture = cv2.VideoCapture(
        str(video_path)
    )

    if not capture.isOpened():
        print(
            f"[ERROR] Could not open: {video_path}"
        )
        return 0

    total_frames = int(
        capture.get(
            cv2.CAP_PROP_FRAME_COUNT
        )
    )

    if total_frames <= 0:
        print(
            f"[ERROR] No frames found: {video_path}"
        )
        capture.release()
        return 0

    frame_positions = [
        int(
            total_frames
            * i
            / (FRAMES_PER_VIDEO + 1)
        )
        for i in range(
            1,
            FRAMES_PER_VIDEO + 1
        )
    ]

    saved_count = 0

    for frame_number in frame_positions:

        capture.set(
            cv2.CAP_PROP_POS_FRAMES,
            frame_number
        )

        success, frame = capture.read()

        if not success:
            print(
                f"[WARNING] Failed frame "
                f"{frame_number} in {video_path.name}"
            )
            continue

        output_name = (
            f"{label}_{video_id}"
            f"_frame_{frame_number:06d}.jpg"
        )

        output_path = (
            output_dir
            / output_name
        )

        success = cv2.imwrite(
            str(output_path),
            frame
        )

        if success:
            saved_count += 1

    capture.release()

    print(
        f"[{label.upper()}] "
        f"{video_path.name}: "
        f"{saved_count}/{FRAMES_PER_VIDEO} frames"
    )

    return saved_count


def process_dataset(
    video_dir: Path,
    output_dir: Path,
    label: str
) -> tuple[int, int]:

    if not video_dir.exists():
        print(
            f"[ERROR] Video directory does not exist:"
            f"\n{video_dir}"
        )
        return 0, 0

    videos = sorted(
        video_dir.glob("*.mp4")
    )

    if not videos:
        print(
            f"[ERROR] No MP4 videos found:"
            f"\n{video_dir}"
        )
        return 0, 0

    print()
    print("=" * 70)
    print(f"Processing {label.upper()} videos")
    print(f"Source: {video_dir}")
    print(f"Videos: {len(videos)}")
    print(f"Frames per video: {FRAMES_PER_VIDEO}")
    print("=" * 70)

    total_saved = 0

    for video_path in videos:

        total_saved += extract_frames_from_video(
            video_path=video_path,
            output_dir=output_dir,
            label=label
        )

    return len(videos), total_saved


def main():

    print()
    print("=" * 70)
    print("DeepGuard AI - FaceForensics++ Frame Extraction")
    print("=" * 70)

    REAL_OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    FAKE_OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    real_videos, real_frames = process_dataset(
        video_dir=REAL_VIDEO_DIR,
        output_dir=REAL_OUTPUT_DIR,
        label="real"
    )

    fake_videos, fake_frames = process_dataset(
        video_dir=FAKE_VIDEO_DIR,
        output_dir=FAKE_OUTPUT_DIR,
        label="fake"
    )

    print()
    print("=" * 70)
    print("FRAME EXTRACTION COMPLETE")
    print("=" * 70)

    print(
        f"REAL videos processed: {real_videos}"
    )

    print(
        f"REAL frames created:   {real_frames}"
    )

    print(
        f"FAKE videos processed: {fake_videos}"
    )

    print(
        f"FAKE frames created:   {fake_frames}"
    )

    print()
    print(
        f"REAL output: {REAL_OUTPUT_DIR}"
    )

    print(
        f"FAKE output: {FAKE_OUTPUT_DIR}"
    )


if __name__ == "__main__":
    main()