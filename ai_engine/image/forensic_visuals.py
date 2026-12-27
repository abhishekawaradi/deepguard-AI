from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageChops, ImageEnhance
import io


def generate_ela_heatmap(
    image_path: Path,
    output_path: Path,
    quality: int = 90,
    scale: int = 20
):
    """
    Generate an ELA visualization.

    ELA is an investigative signal and does not by itself
    prove that an image has been manipulated.
    """

    original = Image.open(image_path).convert("RGB")

    buffer = io.BytesIO()

    original.save(
        buffer,
        format="JPEG",
        quality=quality
    )

    buffer.seek(0)

    recompressed = Image.open(buffer).convert("RGB")

    difference = ImageChops.difference(
        original,
        recompressed
    )

    enhanced = ImageEnhance.Brightness(
        difference
    ).enhance(scale)

    enhanced.save(output_path)

    return output_path


def generate_noise_map(
    image_path: Path,
    output_path: Path
):
    """
    Generate a high-frequency noise visualization.
    """

    image = cv2.imread(str(image_path))

    if image is None:
        raise ValueError("Unable to read image.")

    gray = cv2.cvtColor(
        image,
        cv2.COLOR_BGR2GRAY
    )

    blurred = cv2.GaussianBlur(
        gray,
        (5, 5),
        0
    )

    noise = cv2.absdiff(
        gray,
        blurred
    )

    noise = cv2.normalize(
        noise,
        None,
        0,
        255,
        cv2.NORM_MINMAX
    )

    cv2.imwrite(
        str(output_path),
        noise
    )

    return output_path


def generate_edge_map(
    image_path: Path,
    output_path: Path
):
    """
    Generate an edge visualization.
    """

    image = cv2.imread(str(image_path))

    if image is None:
        raise ValueError("Unable to read image.")

    gray = cv2.cvtColor(
        image,
        cv2.COLOR_BGR2GRAY
    )

    edges = cv2.Canny(
        gray,
        100,
        200
    )

    cv2.imwrite(
        str(output_path),
        edges
    )

    return output_path


def generate_forensic_visuals(
    image_path: Path,
    output_directory: Path
):
    """
    Generate all current forensic visualizations.
    """

    output_directory.mkdir(
        parents=True,
        exist_ok=True
    )

    ela_path = (
        output_directory /
        "ela_heatmap.jpg"
    )

    noise_path = (
        output_directory /
        "noise_map.jpg"
    )

    edge_path = (
        output_directory /
        "edge_map.jpg"
    )

    generate_ela_heatmap(
        image_path,
        ela_path
    )

    generate_noise_map(
        image_path,
        noise_path
    )

    generate_edge_map(
        image_path,
        edge_path
    )

    return {
        "ela_heatmap": str(ela_path),
        "noise_map": str(noise_path),
        "edge_map": str(edge_path)
    }