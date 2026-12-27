from pathlib import Path
import os
from PIL import Image
import hashlib

try:
    from .split_validation import find_cross_split_source_overlap
except ImportError:
    from split_validation import find_cross_split_source_overlap


PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATASET_ROOT = Path(os.environ.get("DATASET_ROOT", PROJECT_ROOT / "datasets")).expanduser()
DATASET_SPLITS = {
    "train": DATASET_ROOT / "train",
    "validation": DATASET_ROOT / "validation",
    "test": DATASET_ROOT / "test",
}


def calculate_hash(file_path: Path) -> str:
    """Calculate SHA-256 hash of an image file."""

    sha256 = hashlib.sha256()

    with open(file_path, "rb") as file:
        while chunk := file.read(1024 * 1024):
            sha256.update(chunk)

    return sha256.hexdigest()


def validate_image(
    image_path: Path
) -> tuple[bool, str | None, tuple[int, int] | None]:

    try:
        with Image.open(image_path) as image:

            image.verify()

        with Image.open(image_path) as image:

            width, height = image.size

        return True, None, (width, height)

    except Exception as error:

        return False, str(error), None


def main():

    print()
    print("=" * 70)
    print("DeepGuard AI - Dataset Validation")
    print("=" * 70)

    total_images = 0
    valid_images = 0
    invalid_images = 0

    hashes: dict[str, list[str]] = {}

    dimensions: dict[str, int] = {}

    class_counts = {
        "train": {
            "real": 0,
            "fake": 0
        },
        "validation": {
            "real": 0,
            "fake": 0
        },
        "test": {
            "real": 0,
            "fake": 0
        }
    }

    invalid_files = []

    for split_name, split_path in DATASET_SPLITS.items():

        print()
        print("-" * 70)
        print(f"Checking {split_name.upper()} dataset")
        print("-" * 70)

        for class_name in ["real", "fake"]:

            class_path = split_path / class_name

            if not class_path.exists():

                print(
                    f"WARNING: Missing directory: {class_path}"
                )

                continue

            image_files = sorted(
                class_path.glob("*.jpg")
            )

            class_counts[
                split_name
            ][
                class_name
            ] = len(image_files)

            print(
                f"{class_name.upper()}: "
                f"{len(image_files)} images"
            )

            for image_path in image_files:

                total_images += 1

                is_valid, error, size = (
                    validate_image(image_path)
                )

                if not is_valid:

                    invalid_images += 1

                    invalid_files.append(
                        (
                            image_path,
                            error
                        )
                    )

                    continue

                valid_images += 1

                width, height = size

                dimension_key = (
                    f"{width}x{height}"
                )

                dimensions[
                    dimension_key
                ] = dimensions.get(
                    dimension_key,
                    0
                ) + 1

                file_hash = calculate_hash(
                    image_path
                )

                hashes.setdefault(
                    file_hash,
                    []
                ).append(
                    str(image_path)
                )

    duplicate_groups = {
        file_hash: paths
        for file_hash, paths in hashes.items()
        if len(paths) > 1
    }

    duplicate_files = sum(
        len(paths)
        for paths in duplicate_groups.values()
    )

    source_id_overlaps = find_cross_split_source_overlap({
        split_name: list(split_path.rglob("*.jpg"))
        for split_name, split_path in DATASET_SPLITS.items()
    })

    print()
    print("=" * 70)
    print("VALIDATION SUMMARY")
    print("=" * 70)

    print()
    print(
        f"Total images:       {total_images}"
    )

    print(
        f"Valid images:       {valid_images}"
    )

    print(
        f"Invalid images:     {invalid_images}"
    )

    print(
        f"Duplicate files:    {duplicate_files}"
    )

    print()
    print("CLASS DISTRIBUTION")
    print("-" * 70)

    for split_name, counts in class_counts.items():

        print(
            f"{split_name.upper():12}"
            f" REAL={counts['real']:4}"
            f"  FAKE={counts['fake']:4}"
        )

    print()
    print("IMAGE DIMENSIONS")
    print("-" * 70)

    for dimension, count in sorted(
        dimensions.items()
    ):

        print(
            f"{dimension}: {count}"
        )

    if invalid_files:

        print()
        print("INVALID FILES")
        print("-" * 70)

        for image_path, error in invalid_files:

            print(
                f"{image_path}"
            )

            print(
                f"  Error: {error}"
            )

    if duplicate_groups:

        print()
        print("DUPLICATE IMAGE GROUPS")
        print("-" * 70)

        for file_hash, paths in duplicate_groups.items():

            print(
                f"SHA-256: {file_hash}"
            )

            for path in paths:

                print(
                    f"  {path}"
                )

    if source_id_overlaps:
        print()
        print("SOURCE VIDEO IDs PRESENT IN MULTIPLE SPLITS")
        print("-" * 70)
        for video_id, split_names in list(source_id_overlaps.items())[:100]:
            print(f"{video_id}: {', '.join(split_names)}")

    print()
    print("=" * 70)

    if invalid_images == 0:

        print(
            "IMAGE INTEGRITY: PASS"
        )

    else:

        print(
            "IMAGE INTEGRITY: REVIEW REQUIRED"
        )

    if duplicate_groups:

        print(
            "DUPLICATE CHECK: REVIEW REQUIRED"
        )

    else:

        print(
            "DUPLICATE CHECK: PASS"
        )

    if source_id_overlaps:
        print("SOURCE SPLIT CHECK: REVIEW REQUIRED")
    else:
        print("SOURCE SPLIT CHECK: PASS (recognized filename patterns only)")

    print("=" * 70)

    print()
    print("Dataset validation completed.")
    return 2 if source_id_overlaps else 0


if __name__ == "__main__":
    raise SystemExit(main())
