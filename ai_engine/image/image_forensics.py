from pathlib import Path
from typing import Any
import io

import cv2
import numpy as np
import piexif
from PIL import Image, ImageChops, ImageEnhance


def extract_exif(image_path: Path) -> dict[str, Any]:
    """
    Extract EXIF metadata from an image.
    """

    result = {
        "present": False,
        "camera_make": None,
        "camera_model": None,
        "software": None,
        "date_time": None,
        "gps_present": False,
        "raw_tags": {}
    }

    try:
        exif_data = piexif.load(str(image_path))

        for ifd_name in ["0th", "Exif", "GPS"]:
            ifd = exif_data.get(ifd_name, {})

            if ifd:
                result["present"] = True

        zeroth = exif_data.get("0th", {})
        exif_ifd = exif_data.get("Exif", {})
        gps_ifd = exif_data.get("GPS", {})

        def decode_value(value):
            if isinstance(value, bytes):
                try:
                    return value.decode("utf-8", errors="replace").strip("\x00")
                except Exception:
                    return str(value)

            return value

        make = zeroth.get(piexif.ImageIFD.Make)
        model = zeroth.get(piexif.ImageIFD.Model)
        software = zeroth.get(piexif.ImageIFD.Software)
        date_time = exif_ifd.get(piexif.ExifIFD.DateTimeOriginal)

        result["camera_make"] = decode_value(make) if make else None
        result["camera_model"] = decode_value(model) if model else None
        result["software"] = decode_value(software) if software else None
        result["date_time"] = decode_value(date_time) if date_time else None
        result["gps_present"] = bool(gps_ifd)

        raw_tags = {}

        for ifd_name in ["0th", "Exif", "GPS"]:
            for tag, value in exif_data.get(ifd_name, {}).items():
                raw_tags[f"{ifd_name}:{tag}"] = decode_value(value)

        result["raw_tags"] = raw_tags

    except Exception as exc:
        result["error"] = str(exc)

    return result


def calculate_image_statistics(image_path: Path) -> dict[str, Any]:
    """
    Calculate basic image statistics that can support forensic analysis.
    """

    image = cv2.imread(str(image_path))

    if image is None:
        raise ValueError("Unable to decode image.")

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    mean_intensity = float(np.mean(gray))
    standard_deviation = float(np.std(gray))

    laplacian_variance = float(
        cv2.Laplacian(gray, cv2.CV_64F).var()
    )

    return {
        "mean_intensity": round(mean_intensity, 4),
        "intensity_std": round(standard_deviation, 4),
        "laplacian_variance": round(laplacian_variance, 4),
        "width": int(image.shape[1]),
        "height": int(image.shape[0]),
        "channels": int(image.shape[2]) if len(image.shape) == 3 else 1
    }


def perform_ela(
    image_path: Path,
    quality: int = 90,
    scale: int = 20
) -> dict[str, Any]:
    """
    Perform Error Level Analysis (ELA).

    ELA highlights differences between the original JPEG
    and a recompressed version.

    Important:
    ELA is an investigative signal, NOT proof of manipulation.
    """

    try:
        original = Image.open(image_path).convert("RGB")

        temporary_buffer = io.BytesIO()

        original.save(
            temporary_buffer,
            format="JPEG",
            quality=quality
        )

        temporary_buffer.seek(0)

        recompressed = Image.open(temporary_buffer).convert("RGB")

        difference = ImageChops.difference(
            original,
            recompressed
        )

        extrema = difference.getextrema()

        max_difference = max(
            channel_max
            for _, channel_max in extrema
        )

        if max_difference == 0:
            max_difference = 1

        enhanced = ImageEnhance.Brightness(
            difference
        ).enhance(scale)

        ela_array = np.array(enhanced)

        mean_error = float(np.mean(ela_array))
        max_error = int(np.max(ela_array))

        std_error = float(np.std(ela_array))

        return {
            "available": True,
            "jpeg_quality": quality,
            "scale": scale,
            "mean_error": round(mean_error, 4),
            "std_error": round(std_error, 4),
            "max_error": max_error,
            "interpretation": (
                "ELA differences detected. "
                "This is an investigative signal and "
                "does not by itself prove image manipulation."
            )
        }

    except Exception as exc:
        return {
            "available": False,
            "error": str(exc)
        }


def analyze_compression(image_path: Path) -> dict[str, Any]:
    """
    Analyze basic JPEG/compression characteristics.
    """

    try:
        with Image.open(image_path) as image:
            image_format = image.format
            file_size = image_path.stat().st_size

            result = {
                "format": image_format,
                "file_size_bytes": file_size,
                "jpeg": image_format == "JPEG",
                "compression_signal": "not_applicable"
            }

            if image_format == "JPEG":
                result["compression_signal"] = (
                    "JPEG compression detected. "
                    "Further quantization analysis recommended."
                )

            return result

    except Exception as exc:
        return {
            "error": str(exc)
        }


def run_image_forensics(image_path: Path) -> dict[str, Any]:
    """
    Run the complete current image forensic pipeline.
    """

    image_path = Path(image_path)

    if not image_path.exists():
        raise FileNotFoundError(
            f"Image not found: {image_path}"
        )

    exif = extract_exif(image_path)

    statistics = calculate_image_statistics(
        image_path
    )

    ela = perform_ela(
        image_path
    )

    compression = analyze_compression(
        image_path
    )

    return {
        "exif": exif,
        "image_statistics": statistics,
        "ela": ela,
        "compression": compression
    }