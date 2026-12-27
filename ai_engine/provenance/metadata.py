from pathlib import Path
from PIL import Image
from PIL.ExifTags import TAGS


def extract_image_metadata(file_path: str | Path) -> dict:
    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")

    metadata = {
        "filename": path.name,
        "extension": path.suffix.lower(),
        "file_size_bytes": path.stat().st_size,
        "format": None,
        "width": None,
        "height": None,
        "exif_present": False,
        "exif": {},
    }

    try:
        with Image.open(path) as image:
            metadata["format"] = image.format
            metadata["width"] = image.width
            metadata["height"] = image.height

            exif_data = image.getexif()

            if exif_data:
                metadata["exif_present"] = True

                for tag_id, value in exif_data.items():
                    tag_name = TAGS.get(tag_id, str(tag_id))

                    if isinstance(value, bytes):
                        value = value.decode(
                            "utf-8",
                            errors="replace",
                        )

                    metadata["exif"][tag_name] = str(value)

    except Exception as exc:
        metadata["metadata_error"] = str(exc)

    return metadata
