from pathlib import Path

import pytesseract
from PIL import Image, ImageOps, ImageFilter

TESSERACT_EXE = Path(
    r"C:\Program Files\Tesseract-OCR\tesseract.exe"
)


class OCREngineUnavailable(RuntimeError):
    """Raised when the Python wrapper exists but the Tesseract binary does not."""

if TESSERACT_EXE.exists():
    pytesseract.pytesseract.tesseract_cmd = str(TESSERACT_EXE)


def preprocess_image(image: Image.Image) -> Image.Image:
    image = ImageOps.exif_transpose(image)

    if image.mode != "RGB":
        image = image.convert("RGB")

    gray = ImageOps.grayscale(image)
    gray = ImageOps.autocontrast(gray)
    gray = gray.filter(ImageFilter.SHARPEN)

    return gray


def extract_text_from_image(
    file_path: str | Path,
    lang: str = "eng",
) -> dict:
    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(
            f"Image file not found: {path}"
        )

    try:
        with Image.open(path) as image:
            original_width, original_height = image.size

            processed = preprocess_image(image)

            text = pytesseract.image_to_string(
                processed,
                lang=lang,
            )

            data = pytesseract.image_to_data(
                processed,
                lang=lang,
                output_type=pytesseract.Output.DICT,
            )

    except pytesseract.pytesseract.TesseractNotFoundError as exc:
        raise OCREngineUnavailable(
            "Tesseract OCR is not installed or is not available on PATH."
        ) from exc
    except Exception as exc:
        raise RuntimeError(
            f"OCR processing failed: {exc}"
        ) from exc

    words = []
    confidences = []

    for index, raw_word in enumerate(
        data.get("text", [])
    ):
        word = str(raw_word).strip()

        if not word:
            continue

        confidence_raw = data["conf"][index]

        try:
            confidence = float(confidence_raw)
        except (TypeError, ValueError):
            continue

        if confidence >= 0:
            words.append(word)
            confidences.append(confidence)

    average_confidence = (
        sum(confidences) / len(confidences)
        if confidences
        else 0.0
    )

    cleaned_text = " ".join(text.split())

    return {
        "status": "OCR_COMPLETED",
        "engine": "Tesseract OCR",
        "language": lang,
        "image": {
            "width": original_width,
            "height": original_height,
        },
        "text": cleaned_text,
        "raw_text": text,
        "word_count": len(words),
        "words": words,
        "average_confidence": round(
            average_confidence,
            2,
        ),
    }
