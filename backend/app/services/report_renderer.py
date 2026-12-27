"""Data-driven PDF and self-contained HTML rendering for forensic snapshots."""

from __future__ import annotations

import base64
import html
import io
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from PIL import ImageOps
from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab import __file__ as reportlab_package_file
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    Image,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    PageBreakIfNotEmpty,
    Spacer,
    Table,
    LongTable,
    TableStyle,
)

from backend.app.services import evidence_service


logger = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[3]
STORAGE_DIR = PROJECT_ROOT / "storage"
MAX_IMAGE_BYTES = 24 * 1024 * 1024
MAX_IMAGE_PIXELS = 48_000_000
_REPORTLAB_FONTS = Path(reportlab_package_file).resolve().parent / "fonts"
try:
    pdfmetrics.registerFont(TTFont("DeepGuardSans", str(_REPORTLAB_FONTS / "Vera.ttf")))
    pdfmetrics.registerFont(TTFont("DeepGuardSans-Bold", str(_REPORTLAB_FONTS / "VeraBd.ttf")))
    pdfmetrics.registerFontFamily(
        "DeepGuardSans",
        normal="DeepGuardSans",
        bold="DeepGuardSans-Bold",
        italic="DeepGuardSans",
        boldItalic="DeepGuardSans-Bold",
    )
    FONT_REGULAR = "DeepGuardSans"
    FONT_BOLD = "DeepGuardSans-Bold"
except (OSError, ValueError):
    FONT_REGULAR = "Helvetica"
    FONT_BOLD = "Helvetica-Bold"

NAVY = colors.HexColor("#14283F")
INK = colors.HexColor("#1F2F40")
MUTED = colors.HexColor("#667789")
TEAL = colors.HexColor("#147D78")
PALE = colors.HexColor("#F3F6F8")
LINE = colors.HexColor("#D8E0E7")
WHITE = colors.white
AMBER = colors.HexColor("#A96712")
RED = colors.HexColor("#A43E42")
GREEN = colors.HexColor("#317458")
BLUE = colors.HexColor("#365E89")

_ALLOWED_ARTIFACT_GROUPS = {"forensics", "audio_forensics", "video_forensics"}
_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
_SENSITIVE_KEYS = {
    "password", "password_hash", "secret", "token", "access_token", "refresh_token",
    "authorization", "auth_header", "api_key", "cookie", "session", "credential",
}
_PRIVATE_PATH_KEYS = {
    "path", "file_path", "filepath", "original_path", "working_path", "storage_path",
    "original_relative_path", "working_relative_path", "original_storage_reference",
    "working_copy_reference", "absolute_path", "source_path", "artifact_path",
}


@dataclass(frozen=True)
class ReportFigure:
    label: str
    caption: str
    content: bytes
    mime_type: str


def _record(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _rows(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _first(mapping: Any, *keys: str) -> Any:
    source = _record(mapping)
    for key in keys:
        value = source.get(key)
        if value is not None and value != "":
            return value
    return None


def _display(value: Any, *, missing: str = "Not reported") -> str:
    if value is None or value == "":
        return missing
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return str(value).replace("\r", " ").strip()


def _short_label(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value).replace("_", " ").replace("-", " ")).strip().title()


def _safe_scalar(value: Any, *, limit: int = 2200) -> str | None:
    if value is None or isinstance(value, bool):
        return _display(value)
    if isinstance(value, (str, int, float)):
        result = str(value).strip()
        if not result:
            return None
        if len(result) > limit:
            return result[:limit].rstrip() + " [display truncated; complete value remains in the JSON snapshot]"
        return result
    if isinstance(value, list):
        # Numeric feature vectors and landmark arrays are not useful as prose.
        if len(value) > 16 and all(isinstance(item, (int, float)) for item in value):
            return f"{len(value)} numeric values recorded"
        items = [_safe_scalar(item, limit=240) for item in value[:24]]
        text = "; ".join(item for item in items if item)
        if len(value) > 24:
            text += f"; and {len(value) - 24} more entries"
        return text[:limit]
    return None


def _flatten_details(value: Any, *, prefix: str = "", depth: int = 0, limit: int = 36) -> list[tuple[str, str]]:
    """Flatten useful analysis fields without exposing private paths or secrets."""
    output: list[tuple[str, str]] = []
    if depth > 5 or len(output) >= limit:
        return output
    if isinstance(value, dict):
        for key, child in value.items():
            normalized_key = str(key).casefold()
            if any(part in normalized_key for part in _SENSITIVE_KEYS | _PRIVATE_PATH_KEYS):
                continue
            if normalized_key in {"visual_artifacts", "evidence", "debug", "traceback", "error_trace"}:
                continue
            name = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(child, dict):
                output.extend(_flatten_details(child, prefix=name, depth=depth + 1, limit=limit - len(output)))
            elif isinstance(child, list) and child and all(isinstance(item, dict) for item in child):
                output.append((name, f"{len(child)} records"))
            else:
                value_text = _safe_scalar(child)
                if value_text is not None:
                    output.append((name, value_text))
            if len(output) >= limit:
                break
    elif isinstance(value, list):
        for index, child in enumerate(value[:limit]):
            if isinstance(child, dict):
                output.extend(_flatten_details(child, prefix=f"{prefix}[{index}]" if prefix else f"Item {index + 1}", depth=depth + 1, limit=limit - len(output)))
            else:
                value_text = _safe_scalar(child)
                if value_text is not None:
                    output.append((f"{prefix} {index + 1}".strip(), value_text))
            if len(output) >= limit:
                break
    return output


def _to_image_bytes(source: Path) -> tuple[bytes, str, tuple[int, int]] | None:
    try:
        if not source.is_file() or source.stat().st_size <= 0 or source.stat().st_size > MAX_IMAGE_BYTES:
            return None
        with PILImage.open(source) as opened:
            if opened.width * opened.height > MAX_IMAGE_PIXELS:
                logger.warning("Skipping unusually large report image: %s", source.name)
                return None
            image = ImageOps.exif_transpose(opened)
            image.load()
            image.thumbnail((2400, 1800), PILImage.Resampling.LANCZOS)
            dimensions = image.size
            has_alpha = image.mode in {"RGBA", "LA"} or (image.mode == "P" and "transparency" in image.info)
            stream = io.BytesIO()
            if has_alpha:
                image.convert("RGBA").save(stream, format="PNG", optimize=True)
                mime_type = "image/png"
            else:
                image.convert("RGB").save(stream, format="JPEG", quality=90, optimize=True)
                mime_type = "image/jpeg"
            return stream.getvalue(), mime_type, dimensions
    except (OSError, ValueError, PILImage.DecompressionBombError) as exc:
        logger.warning("Skipping unreadable report image %s: %s", source.name, exc)
    except Exception:
        logger.exception("Could not prepare report image %s", source.name)
    return None


def _original_figure(evidence: dict[str, Any]) -> ReportFigure | None:
    mime_type = str(evidence.get("mime_type") or "").lower()
    reference = evidence.get("original_storage_reference")
    if not mime_type.startswith("image/") or not isinstance(reference, str) or not reference:
        return None
    path = evidence_service.private_path(reference)
    if path is None:
        logger.warning("Original evidence reference was rejected by the private vault path guard")
        return None
    try:
        if evidence.get("sha256") and evidence_service.sha256_file(path) != evidence["sha256"]:
            logger.error("Preserved evidence hash did not match the report snapshot; omitting its preview")
            return None
    except OSError:
        logger.warning("Preserved original image could not be read for the report")
        return None
    prepared = _to_image_bytes(path)
    if not prepared:
        return None
    payload, resolved_mime, _dimensions = prepared
    filename = _display(evidence.get("original_filename"), missing="original evidence")
    return ReportFigure(
        "Original evidence",
        f"Original evidence preview - {filename} (preserved bytes are SHA-256 verified)",
        payload,
        resolved_mime,
    )


def _walk_paths(value: Any, *, key: str = ""):
    if isinstance(value, dict):
        for child_key, child in value.items():
            yield from _walk_paths(child, key=str(child_key))
    elif isinstance(value, list):
        for child in value:
            yield from _walk_paths(child, key=key)
    elif isinstance(value, str):
        yield key, value


def _artifact_label(key: str, reference: str) -> str:
    combined = f"{key} {Path(reference).stem}".casefold().replace("_", " ").replace("-", " ")
    labels = (
        (("gradcam", "grad cam"), "Grad-CAM"),
        (("ela", "error level"), "Error Level Analysis (ELA)"),
        (("face landmark", "landmark"), "Facial Landmarks"),
        (("face detection", "face detect"), "Face Detection"),
        (("spectrogram",), "Spectrogram"),
        (("waveform",), "Waveform"),
        (("mfcc",), "MFCC"),
        (("noise map",), "Noise Map"),
        (("edge map",), "Edge Map"),
        (("frame",), "Video Frame"),
    )
    for tokens, label in labels:
        if any(token in combined for token in tokens):
            return label
    return _short_label(key or Path(reference).stem)


def _artifact_candidate(reference: str, expected_sha256: str) -> Path | None:
    normalized = reference.replace("\\", "/").strip()
    while normalized.startswith("./"):
        normalized = normalized[2:]
    parts = PurePosixPath(normalized).parts
    if (
        len(parts) < 4
        or parts[0].casefold() != "storage"
        or parts[1].casefold() not in _ALLOWED_ARTIFACT_GROUPS
        or parts[2].casefold() != expected_sha256.casefold()
        or Path(parts[-1]).suffix.casefold() not in _IMAGE_SUFFIXES
    ):
        return None
    candidate = (PROJECT_ROOT.joinpath(*parts)).resolve()
    try:
        relative = candidate.relative_to(STORAGE_DIR.resolve())
    except ValueError:
        return None
    if (
        len(relative.parts) < 3
        or relative.parts[0].casefold() not in _ALLOWED_ARTIFACT_GROUPS
        or relative.parts[1].casefold() != expected_sha256.casefold()
    ):
        return None
    return candidate


def _derived_figures(evidence: dict[str, Any], analysis: dict[str, Any]) -> list[ReportFigure]:
    expected_sha256 = str(evidence.get("sha256") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        return []
    source_report = _record(analysis.get("source_report"))
    candidates: list[tuple[str, Path]] = []
    seen: set[Path] = set()
    for label, reference in _walk_paths(source_report):
        if not re.search(r"\.(?:jpe?g|png|webp|gif|bmp|tiff?)$", reference, re.IGNORECASE):
            continue
        path = _artifact_candidate(reference, expected_sha256)
        if path is not None and path not in seen:
            candidates.append((_artifact_label(label, reference), path))
            seen.add(path)
    figures: list[ReportFigure] = []
    for label, path in candidates:
        prepared = _to_image_bytes(path)
        if not prepared:
            continue
        payload, mime_type, _dimensions = prepared
        figures.append(ReportFigure(label, f"Derived forensic visualization - {label}", payload, mime_type))
    return figures


def _analysis_for_evidence(report: dict[str, Any], evidence: dict[str, Any]) -> dict[str, Any] | None:
    evidence_id = evidence.get("evidence_id")
    analysis_id = evidence.get("analysis_id")
    for row in _rows(report.get("analysis")):
        if not isinstance(row, dict):
            continue
        if evidence_id and row.get("evidence_id") == evidence_id:
            return row
        if analysis_id and row.get("analysis_id") == analysis_id:
            return row
    return None


def _evidence_views(report: dict[str, Any]) -> list[dict[str, Any]]:
    views = []
    for evidence in _rows(report.get("evidence")):
        if not isinstance(evidence, dict):
            continue
        analysis = _analysis_for_evidence(report, evidence)
        figures: list[ReportFigure] = []
        original = _original_figure(evidence)
        if original:
            figures.append(original)
        if analysis:
            figures.extend(_derived_figures(evidence, analysis))
        views.append({"evidence": evidence, "analysis": analysis, "figures": figures})
    return views


def _figure_grid(figures: list[ReportFigure], *, start_number: int = 1) -> tuple[list[Any], int]:
    story: list[Any] = []
    cells = []
    number = start_number
    image_width = 78 * mm
    image_height = 54 * mm
    caption_style = ParagraphStyle(
        "FigureCaption", fontName="Helvetica", fontSize=7.7, leading=10,
        textColor=MUTED, alignment=TA_LEFT, spaceBefore=4,
    )
    for figure in figures:
        caption = figure.caption
        if figure.label.casefold() == "grad-cam":
            caption += ". Grad-CAM indicates regions contributing to the model prediction; it is explanatory output, not independent proof of manipulation"
        elif figure.label.casefold() == "error level analysis (ela)":
            caption += ". ELA is an investigative signal and does not independently establish manipulation"
        number_label = f"Figure {number}. {caption}"
        try:
            image = Image(io.BytesIO(figure.content), width=image_width, height=image_height, kind="proportional", lazy=0)
            cell = [image, Paragraph(_para(number_label), caption_style)]
            cells.append(cell)
            number += 1
        except Exception:
            logger.exception("A report figure could not be added; continuing without it")
    for offset in range(0, len(cells), 2):
        pair = cells[offset:offset + 2]
        if len(pair) == 1:
            pair.append(Paragraph("", caption_style))
        grid = Table([pair], colWidths=[83 * mm, 83 * mm], hAlign="LEFT")
        grid.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ]))
        story.append(grid)
    return story, number


def _paragraph_text(value: Any) -> str:
    text = _display(value)
    # ReportLab's built-in fonts are WinAnsi. Replace unsupported line separators
    # while retaining ordinary Unicode punctuation and readable line breaks.
    return text.replace("\u2028", " ").replace("\u2029", " ").replace("\x00", "")


def _para(value: Any) -> str:
    return escape(_paragraph_text(value)).replace("\n", "<br/>")


def _assessment_color(assessment: str) -> colors.Color:
    if assessment in {"LIKELY_MANIPULATED"}:
        return RED
    if assessment in {"SUSPICIOUS_INDICATORS"}:
        return AMBER
    if assessment in {"LIKELY_AUTHENTIC", "CONSISTENT_WITH_AUTHENTIC", "NO_SIGNIFICANT_INDICATORS"}:
        return GREEN
    if assessment == "INSUFFICIENT_EVIDENCE":
        return BLUE
    return MUTED


def _styles():
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle("CoverBrand", fontName=FONT_BOLD, fontSize=26, leading=30, textColor=NAVY, spaceAfter=3))
    styles.add(ParagraphStyle("CoverSub", fontName=FONT_REGULAR, fontSize=11, leading=15, textColor=MUTED, tracking=1.2))
    styles.add(ParagraphStyle("CoverTitle", fontName=FONT_BOLD, fontSize=19, leading=24, textColor=INK, spaceAfter=8))
    styles.add(ParagraphStyle("SectionTitle", fontName=FONT_BOLD, fontSize=13, leading=17, textColor=NAVY, spaceBefore=11, spaceAfter=7, keepWithNext=True))
    styles.add(ParagraphStyle("SubTitle", fontName=FONT_BOLD, fontSize=9.2, leading=12, textColor=TEAL, spaceBefore=8, spaceAfter=5, keepWithNext=True))
    styles.add(ParagraphStyle("BodyDG", fontName=FONT_REGULAR, fontSize=8.6, leading=12, textColor=INK, spaceAfter=4))
    styles.add(ParagraphStyle("SmallDG", fontName=FONT_REGULAR, fontSize=7.3, leading=9.5, textColor=MUTED))
    styles.add(ParagraphStyle("TableDG", fontName=FONT_REGULAR, fontSize=7.2, leading=9.1, textColor=INK, wordWrap="CJK"))
    styles.add(ParagraphStyle("TableHeadDG", fontName=FONT_BOLD, fontSize=7.2, leading=9, textColor=WHITE, wordWrap="CJK"))
    styles.add(ParagraphStyle("CellLabelDG", fontName=FONT_BOLD, fontSize=7.2, leading=9, textColor=MUTED, wordWrap="CJK"))
    styles.add(ParagraphStyle("AssessmentDG", fontName=FONT_BOLD, fontSize=16, leading=20, textColor=WHITE, alignment=TA_LEFT))
    styles.add(ParagraphStyle("CardLabelDG", fontName=FONT_BOLD, fontSize=7.5, leading=9, textColor=WHITE, tracking=1))
    styles.add(ParagraphStyle("BrandCaption", fontName=FONT_BOLD, fontSize=8, leading=10, textColor=TEAL, tracking=1))
    styles.add(ParagraphStyle("DisclaimerDG", fontName=FONT_REGULAR, fontSize=8.2, leading=11.5, textColor=INK))
    return styles


def _make_table(rows: list[list[Any]], widths: list[float], *, header: bool = True, repeat_rows: int = 1) -> Table:
    table_class = LongTable if len(rows) > 20 else Table
    table = table_class(rows, colWidths=widths, repeatRows=repeat_rows if header else 0, hAlign="LEFT", splitByRow=1)
    commands = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.35, LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
    if header:
        commands.extend([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, PALE]),
        ])
    else:
        commands.extend([("ROWBACKGROUNDS", (0, 0), (-1, -1), [WHITE, PALE])])
    table.setStyle(TableStyle(commands))
    return table


def _key_value_table(pairs: list[tuple[str, Any]], styles, *, widths: tuple[float, float] | None = None) -> Table:
    col_widths = list(widths or (44 * mm, 122 * mm))
    rows = [[Paragraph(_para(label), styles["CellLabelDG"]), Paragraph(_para(value), styles["TableDG"])] for label, value in pairs]
    return _make_table(rows, col_widths, header=False, repeat_rows=0)


def _summary_text(report: dict[str, Any]) -> str:
    conclusion = _record(report.get("conclusion"))
    return str(_first(conclusion, "interpretation") or "No analyst interpretation was supplied. Automated outputs are retained as observations and model results; they do not independently establish authenticity or manipulation.")


def _uncertainty_summary(report: dict[str, Any]) -> str:
    statuses = []
    for analysis in _rows(report.get("analysis")):
        if not isinstance(analysis, dict):
            continue
        status = _first(_record(_record(analysis.get("normalized")).get("uncertainty")), "status")
        if status:
            statuses.append(str(status))
    if statuses:
        return ", ".join(dict.fromkeys(statuses))
    return "Not quantified" if _rows(report.get("uncertainty")) else "Not reported"


def _modalities(report: dict[str, Any]) -> str:
    summary = _record(report.get("executive_summary"))
    values = _rows(summary.get("modalities_analyzed"))
    if not values:
        values = list(dict.fromkeys(str(item.get("modality") or item.get("analysis_type") or "") for item in _rows(report.get("evidence")) if isinstance(item, dict)))
    return ", ".join(str(value) for value in values if value) or "Not reported"


def _model_rows(analysis: dict[str, Any]) -> list[tuple[str, Any]]:
    normalized = _record(analysis.get("normalized"))
    source = _record(analysis.get("source_report"))
    classification = _record(normalized.get("classification"))
    output = _record(normalized.get("model_output"))
    reproducibility = _record(normalized.get("reproducibility"))
    calibration_data = _record(_first(output, "calibration")) or _record(normalized.get("calibration"))
    calibration = (
        calibration_data.get("status")
        or _first(output, "calibration_status")
        or _first(classification, "calibration_status")
        or normalized.get("calibration_status")
        or "NOT_CONFIGURED"
    )
    calibration = {
        "VALIDATION_PENDING": "INSUFFICIENT_DATA",
        "NOT_CALIBRATED": "INSUFFICIENT_DATA",
        "CALIBRATING": "INSUFFICIENT_DATA",
        "VALIDATION_FAILED": "EVALUATION_FAILED",
        "ARTIFACT_INVALID": "INVALID_ARTIFACT",
    }.get(calibration, calibration)
    if calibration == "CALIBRATED" and not (
        calibration_data.get("artifact_compatible") is True
        and calibration_data.get("evaluation_complete") is True
        and calibration_data.get("integrity_verified") is True
    ):
        calibration = "INVALID_ARTIFACT"
    raw_classification = _record(_first(source, "deepfake_classification", "classification", "ai_classification"))
    raw_probability = _first(output, "raw_model_probability")
    score = raw_probability if raw_probability is not None else _first(output, "raw_score")
    if raw_probability is not None:
        score_basis = "Raw model output (uncalibrated)"
    elif score is not None:
        score_basis = "Recorded output score (uncalibrated)"
    else:
        score_basis = None
    if score is None:
        score = _first(classification, "model_score", "model_probability")
        if score is not None:
            score_basis = "Raw model output (uncalibrated)"
    calibrated = _first(output, "calibrated_probability")
    if not (
        calibration == "CALIBRATED"
        and calibration_data.get("artifact_compatible") is True
        and calibration_data.get("evaluation_complete") is True
        and calibration_data.get("integrity_verified") is True
    ):
        calibrated = None
    evaluation_metrics = _record(calibration_data.get("metrics"))
    raw_metrics = _record(evaluation_metrics.get("raw"))
    scaled_metrics = _record(evaluation_metrics.get("temperature_scaled"))
    fit_metrics = _record(calibration_data.get("fit_metrics"))
    fit_raw_metrics = _record(fit_metrics.get("raw"))
    fit_scaled_metrics = _record(fit_metrics.get("temperature_scaled"))
    model_name = _first(output, "model_name") or _first(classification, "model_name", "model")
    version = _first(reproducibility, "model_version", "version") or normalized.get("model_version")
    if score is None:
        score = _first(raw_classification, "fake_probability", "mean_fake_probability", "score")
        if score is not None:
            score_basis = "Raw model output (uncalibrated)"
    if score is None:
        score = _first(raw_classification, "risk_score")
        if score is not None:
            score_basis = "Recorded risk score (not a probability)"
    if score is None and analysis.get("risk_score") is not None:
        score = analysis.get("risk_score")
        score_basis = "Recorded risk score (not a probability)"
    weights_hash = _first(reproducibility, "weights_sha256", "model_weights_sha256") or _first(raw_classification, "weights_sha256", "model_weights_sha256")
    preprocessing = _first(reproducibility, "preprocessing_version", "preprocessing") or _first(raw_classification, "preprocessing_version")
    threshold = _first(reproducibility, "threshold_version", "threshold") or _first(raw_classification, "threshold_version")
    device = _first(reproducibility, "device") or _first(raw_classification, "device")
    prediction = _first(classification, "label", "model_prediction") or analysis.get("prediction") or _first(raw_classification, "prediction", "label")
    return [
        ("Analysis type", analysis.get("analysis_type")),
        ("Model", model_name),
        ("Model version", version),
        ("Prediction", prediction),
        ("Recorded score", score),
        ("Score basis", score_basis or "Not reported"),
        ("Calibrated probability", calibrated),
        ("Calibration status", "NOT AVAILABLE" if calibration is None or calibration == "CALIBRATION_NOT_AVAILABLE" else calibration),
        ("Calibration method", calibration_data.get("method") or "Not configured"),
        ("Calibration artifact ID", calibration_data.get("artifact_id")),
        ("Calibration artifact integrity verified", calibration_data.get("integrity_verified")),
        ("Calibration temperature", calibration_data.get("temperature") if calibration_data.get("temperature") is not None else "Not available"),
        ("Training samples", calibration_data.get("training_sample_count") if calibration_data.get("training_sample_count") is not None else "Not available"),
        ("Calibration samples", calibration_data.get("calibration_sample_count") if calibration_data.get("calibration_sample_count") is not None else "Not available"),
        ("Calibration evaluation samples", calibration_data.get("evaluation_sample_count") if calibration_data.get("evaluation_sample_count") is not None else "Not available"),
        ("Training data identifier / split", _dataset_split(calibration_data.get("training_data"))),
        ("Calibration data identifier / split", _dataset_split(calibration_data.get("calibration_data"))),
        ("Evaluation data identifier / split", _dataset_split(calibration_data.get("evaluation_data"))),
        ("Training manifest SHA-256", _manifest_hash(calibration_data.get("training_data"))),
        ("Calibration manifest SHA-256", _manifest_hash(calibration_data.get("calibration_data"))),
        ("Evaluation manifest SHA-256", _manifest_hash(calibration_data.get("evaluation_data"))),
        ("Evaluation NLL (raw / scaled)", _metric_pair(raw_metrics, scaled_metrics, "nll")),
        ("Evaluation Brier (raw / scaled)", _metric_pair(raw_metrics, scaled_metrics, "brier_score")),
        ("Evaluation ECE (raw / scaled)", _metric_pair(raw_metrics, scaled_metrics, "ece")),
        ("Evaluation fake precision (raw / scaled)", _metric_pair(raw_metrics, scaled_metrics, "precision_fake")),
        ("Evaluation fake recall (raw / scaled)", _metric_pair(raw_metrics, scaled_metrics, "recall_fake")),
        ("Evaluation fake F1 (raw / scaled)", _metric_pair(raw_metrics, scaled_metrics, "f1_fake")),
        ("Evaluation ROC-AUC (raw / scaled)", _metric_pair(raw_metrics, scaled_metrics, "roc_auc")),
        ("Calibration-fit NLL (raw / scaled)", _metric_pair(fit_raw_metrics, fit_scaled_metrics, "nll")),
        ("Calibration-fit Brier (raw / scaled)", _metric_pair(fit_raw_metrics, fit_scaled_metrics, "brier_score")),
        ("Calibration-fit ECE (raw / scaled)", _metric_pair(fit_raw_metrics, fit_scaled_metrics, "ece")),
        ("Checkpoint SHA-256", calibration_data.get("checkpoint_sha256")),
        ("Calibration preprocessing version", calibration_data.get("preprocessing_version") or preprocessing),
        ("Calibration explanation", calibration_data.get("reason") or "No compatible evaluated calibration artifact is configured."),
        ("Calibration next action", calibration_data.get("next_action") or "Use modality-specific labeled calibration and evaluation data."),
        ("Weights SHA-256", weights_hash),
        ("Preprocessing version", preprocessing),
        ("Threshold version", threshold),
        ("Device", device),
    ]


def _metric_pair(raw: dict[str, Any], scaled: dict[str, Any], key: str) -> str:
    raw_value = raw.get(key)
    scaled_value = scaled.get(key)
    if raw_value is None or scaled_value is None:
        return "Not available"
    try:
        return f"{float(raw_value):.6g} / {float(scaled_value):.6g}"
    except (TypeError, ValueError):
        return "Not available"


def _dataset_split(value: Any) -> str:
    summary = _record(value)
    dataset_id = summary.get("dataset_id")
    split_id = summary.get("split_id")
    if not dataset_id and not split_id:
        return "Not available"
    return f"{dataset_id or 'dataset not reported'} / {split_id or 'split not reported'} ({summary.get('sample_count', 'sample count not reported')} samples)"


def _manifest_hash(value: Any) -> str:
    digest = _record(value).get("manifest_sha256")
    return digest if isinstance(digest, str) and len(digest) == 64 else "Not available"


def _evidence_metadata(evidence: dict[str, Any], analysis: dict[str, Any] | None) -> list[tuple[str, Any]]:
    acquisition = _record(evidence.get("acquisition_metadata"))
    analysis_report = _record(_record(analysis).get("source_report"))
    rows: list[tuple[str, Any]] = []
    for label, key in (("File format", "format"), ("Image dimensions", "dimensions"), ("EXIF available", "exif_available"),
                       ("Camera", "camera"), ("Software", "software"), ("Creation timestamp", "created_at"),
                       ("Modification timestamp", "modified_at"), ("Compression indicators", "compression"), ("Metadata status", "status")):
        value = _first(acquisition, key)
        if value is None:
            metadata = _record(analysis_report.get("metadata"))
            value = _first(metadata, key, key.replace("_", ""))
        if value is not None and value != "":
            rows.append((label, value))
    mime = str(evidence.get("mime_type") or "").lower()
    if mime.startswith("image/") and not any(label == "EXIF available" for label, _ in rows):
        rows.append(("EXIF metadata", "Not present or not reported"))
    return rows


def _technical_details(analysis: dict[str, Any] | None) -> list[tuple[str, str]]:
    if not analysis:
        return []
    source = _record(analysis.get("source_report"))
    detail: list[tuple[str, str]] = []
    # Metadata, modality analyses, and detection summaries are carried forward
    # verbatim from the source analysis. Visualization paths are rendered above.
    ordered_keys = (
        "metadata", "provenance", "content_provenance", "video", "video_analysis", "audio", "audio_analysis",
        "url", "url_analysis", "url_features", "suspicious_indicators", "text_analysis", "ocr", "entities",
        "risk_assessment", "apk_analysis", "manifest", "permissions", "structure", "strings", "dex", "certificate",
        "provenance_assessment", "explainable_ai", "explainability", "gradcam", "grad_cam", "grad_cam_analysis",
        "ela", "error_level_analysis", "face", "faces", "facial_landmarks", "forensics", "face_forensics", "deepfake_classification",
        "ai_classification", "risk", "evidence_fusion", "findings", "observations", "limitations",
    )
    selected = {key: source[key] for key in ordered_keys if key in source}
    if not selected:
        selected = {key: value for key, value in source.items() if key not in {"visual_artifacts", "evidence"}}
    return _flatten_details(selected, limit=42)


def _modality_title(modality: Any) -> str:
    return {
        "IMAGE": "Image Forensics and Provenance",
        "VIDEO": "Video Overview and Frame Analysis",
        "AUDIO": "Audio Overview and Signal Analysis",
        "URL": "URL Scam Analysis",
        "APK": "APK Static Analysis",
        "TEXT": "OCR and Text Analysis",
        "PROVENANCE": "Content Provenance",
    }.get(str(modality or "").upper(), "Technical Examination")


def _fusion_modality_rows(fusion: dict[str, Any]) -> list[list[Any]]:
    results = _first(fusion, "modality_results", "modalities", "contributions")
    if isinstance(results, dict):
        items = list(results.items())
    elif isinstance(results, list):
        items = [
            (str(_first(item, "modality", "type") or f"Modality {index + 1}"), item)
            for index, item in enumerate(results)
            if isinstance(item, dict)
        ]
    else:
        items = []
    output: list[list[Any]] = []
    for modality, detail in items:
        detail = _record(detail)
        observation = _first(detail, "observation", "summary", "finding", "result", "assessment", "risk_level", "status")
        if observation is None:
            observation = _safe_scalar(detail, limit=700) or "Not reported"
        contribution = _first(detail, "contribution", "weight", "weighted_score", "score", "risk_score", "suspicion_score")
        reliability = _first(detail, "reliability", "evidence_quality", "quality", "confidence")
        relation = _first(detail, "effect", "direction", "relationship", "supporting_or_contradicting", "correlation")
        output.append([modality, observation, contribution, reliability, relation])
    return output


def _finding_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    findings = []
    for row in _rows(report.get("findings")):
        if isinstance(row, dict):
            findings.append(row)
    return findings


def _examiner_review_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    return [row for row in _rows(report.get("examiner_finding_reviews")) if isinstance(row, dict)]


def _examiner_review_story(report: dict[str, Any], styles) -> list[Any]:
    reviews = list(reversed(_examiner_review_rows(report)))
    summary = _record(report.get("examiner_review_summary"))
    story: list[Any] = [Paragraph("Examiner Finding Review History", styles["SectionTitle"])]
    if not reviews:
        story.append(Paragraph("No finding-level examiner reviews were recorded in this report snapshot.", styles["BodyDG"]))
        return story
    story.append(Paragraph(
        f"{summary.get('review_count', len(reviews))} append-only review record(s); "
        f"{summary.get('disagreement_count', 0)} finding-level disagreement(s). "
        "AI findings remain preserved separately from examiner decisions.",
        styles["BodyDG"],
    ))
    rows = [[Paragraph(_para(label), styles["TableHeadDG"]) for label in (
        "Evidence / finding", "Decision", "Reviewer / time", "Original AI observation", "Correction", "Rationale",
    )]]
    for item in reviews:
        original = _record(item.get("original_finding"))
        rows.append([
            Paragraph(_para(f"{item.get('evidence_id')}\n{item.get('finding_id')}"), styles["TableDG"]),
            Paragraph(_para(item.get("decision")), styles["TableDG"]),
            Paragraph(_para(f"{item.get('reviewer_username')}\n{item.get('created_at')}"), styles["TableDG"]),
            Paragraph(_para(_first(original, "observation", "description", "finding")), styles["TableDG"]),
            Paragraph(_para(item.get("corrected_text") or "—"), styles["TableDG"]),
            Paragraph(_para(item.get("rationale")), styles["TableDG"]),
        ])
    story.append(_make_table(rows, [24 * mm, 19 * mm, 29 * mm, 40 * mm, 25 * mm, 27 * mm]))
    if any(item.get("integrity_valid") is not True for item in reviews):
        story.append(Paragraph("One or more review-record hashes failed verification; inspect the JSON snapshot and custody chain.", styles["DisclaimerDG"]))
    return story


def _examiner_review_html(report: dict[str, Any]) -> str:
    reviews = list(reversed(_examiner_review_rows(report)))
    summary = _record(report.get("examiner_review_summary"))
    if not reviews:
        return "<section><h2>Examiner finding review history</h2><p>No finding-level examiner reviews were recorded in this report snapshot.</p></section>"
    rows = []
    for item in reviews:
        original = _record(item.get("original_finding"))
        values = (
            f"{item.get('evidence_id')} / {item.get('finding_id')}", item.get("decision"),
            f"{item.get('reviewer_username')} · {item.get('created_at')}",
            _first(original, "observation", "description", "finding"), item.get("corrected_text"),
            item.get("rationale"), item.get("review_hash"),
            "VALID" if item.get("integrity_valid") is True else "INTEGRITY ISSUE",
        )
        rows.append("<tr>" + "".join(f"<td>{html.escape(_display(value))}</td>" for value in values) + "</tr>")
    review_count = html.escape(_display(summary.get("review_count", len(reviews))))
    disagreement_count = html.escape(_display(summary.get("disagreement_count", 0)))
    return (
        "<section><h2>Examiner finding review history</h2>"
        f"<p>{review_count} review record(s); {disagreement_count} finding-level disagreement(s). AI findings remain preserved separately.</p>"
        "<table class=\"data\"><thead><tr><th>Evidence / finding</th><th>Decision</th><th>Reviewer / time</th><th>Original AI observation</th><th>Correction</th><th>Rationale</th><th>Review hash</th><th>Integrity</th></tr></thead><tbody>"
        + "".join(rows) + "</tbody></table></section>"
    )


def _custody_description(details: Any) -> str:
    safe = []
    for key, value in _record(details).items():
        normalized_key = str(key).casefold()
        if any(part in normalized_key for part in _SENSITIVE_KEYS | _PRIVATE_PATH_KEYS):
            continue
        formatted = _safe_scalar(value, limit=280)
        if formatted:
            safe.append(f"{_short_label(key)}: {formatted}")
    return "; ".join(safe) or "Event recorded in the case custody chain."


def _summary_review_story(report: dict[str, Any], styles) -> list[Any]:
    """Render a concise examiner review from the existing immutable snapshot."""
    case = _record(report.get("case"))
    executive = _record(report.get("executive_summary"))
    conclusion = _record(report.get("conclusion"))
    assessment = str(executive.get("overall_assessment") or conclusion.get("assessment") or "INCONCLUSIVE").upper()
    story: list[Any] = [
        Paragraph("Executive Summary", styles["SectionTitle"]),
        Paragraph(_para(_summary_text(report)), styles["BodyDG"]),
        _key_value_table([
            ("Evidence quality", executive.get("evidence_quality")),
            ("Uncertainty", _uncertainty_summary(report)),
            ("Calibration", _first(_record(report.get("confidence")), "calibration_status") or "CALIBRATION_NOT_AVAILABLE"),
            ("Modalities analyzed", _modalities(report)),
            ("Evidence count", executive.get("evidence_examined", len(_rows(report.get("evidence"))))),
            ("Analysis records", executive.get("analysis_records", len(_rows(report.get("analysis"))))),
        ], styles),
        Paragraph("Case Information", styles["SectionTitle"]),
        _key_value_table([
            ("Case ID", case.get("case_id")), ("Case number", case.get("case_number")),
            ("Title", case.get("title")), ("Analyst", _record(report.get("analyst")).get("username")),
            ("Case status", case.get("status")), ("Priority", case.get("priority")),
            ("Report ID", report.get("report_id")), ("Generated", report.get("generated_at")),
            ("Report version", report.get("report_version")), ("Software version", report.get("software_version")),
        ], styles),
        Paragraph("Evidence Register", styles["SectionTitle"]),
    ]

    evidence = [item for item in _rows(report.get("evidence")) if isinstance(item, dict)]
    if evidence:
        rows = [[Paragraph(_para(label), styles["TableHeadDG"]) for label in
                 ("Evidence ID", "Modality", "Original filename", "SHA-256", "Status")]]
        for item in evidence:
            rows.append([Paragraph(_para(item.get("evidence_id")), styles["TableDG"]),
                         Paragraph(_para(item.get("modality")), styles["TableDG"]),
                         Paragraph(_para(item.get("original_filename")), styles["TableDG"]),
                         Paragraph(_para(item.get("sha256")), styles["TableDG"]),
                         Paragraph(_para(item.get("status")), styles["TableDG"])])
        story.append(_make_table(rows, [27 * mm, 22 * mm, 42 * mm, 50 * mm, 23 * mm]))
    else:
        story.append(Paragraph("No evidence items were recorded for this case snapshot.", styles["BodyDG"]))

    analyses = [row for row in _rows(report.get("analysis"))
                if isinstance(row, dict) and str(row.get("analysis_type") or "").upper() != "FUSION"]
    story.append(Paragraph("Analysis Output", styles["SectionTitle"]))
    if analyses:
        rows = [[Paragraph(_para(label), styles["TableHeadDG"]) for label in
                 ("Modality", "Filename", "Prediction", "Recorded score", "Score interpretation")]]
        for analysis in analyses:
            values = dict(_model_rows(analysis))
            score_interpretation = [str(values.get("Score basis") or "Not reported")]
            calibration_status = str(values.get("Calibration status") or "NOT AVAILABLE")
            calibration_method = values.get("Calibration method")
            if calibration_method and calibration_method != "Not configured":
                score_interpretation.append(f"Method: {calibration_method}")
            calibrated_probability = values.get("Calibrated probability")
            if calibrated_probability not in (None, "", "Not reported"):
                score_interpretation.append(f"Calibrated probability: {calibrated_probability}")
            score_interpretation.append(f"Calibration: {calibration_status}")
            evaluation_count = values.get("Calibration evaluation samples")
            if evaluation_count not in (None, "Not available"):
                score_interpretation.append(f"Independent evaluation samples: {evaluation_count}")
            rows.append([Paragraph(_para(values.get("Analysis type")), styles["TableDG"]),
                         Paragraph(_para(analysis.get("filename")), styles["TableDG"]),
                         Paragraph(_para(values.get("Prediction")), styles["TableDG"]),
                         Paragraph(_para(values.get("Recorded score")), styles["TableDG"]),
                         Paragraph(_para("; ".join(score_interpretation)), styles["TableDG"])])
        story.append(_make_table(rows, [22 * mm, 34 * mm, 38 * mm, 22 * mm, 56 * mm]))
    else:
        story.append(Paragraph("No live analysis records were included in this report snapshot.", styles["BodyDG"]))

    findings = _finding_rows(report)
    story.append(Paragraph("Findings", styles["SectionTitle"]))
    if findings:
        rows = [[Paragraph(_para(label), styles["TableHeadDG"]) for label in
                 ("#", "Observation", "Interpretation", "Assessment")]]
        for number, finding in enumerate(findings, 1):
            rows.append([Paragraph(str(number), styles["TableDG"]),
                         Paragraph(_para(_first(finding, "observation", "finding", "indicator")), styles["TableDG"]),
                         Paragraph(_para(_first(finding, "interpretation", "explanation", "details")), styles["TableDG"]),
                         Paragraph(_para(_first(finding, "assessment", "severity", "confidence")), styles["TableDG"])])
        story.append(_make_table(rows, [9 * mm, 51 * mm, 70 * mm, 34 * mm]))
    else:
        story.append(Paragraph("No structured findings were recorded.", styles["BodyDG"]))
    story.extend(_examiner_review_story(report, styles))

    fusion = _record(report.get("fusion"))
    fusion_rows = _fusion_modality_rows(fusion)
    if fusion_rows:
        story.append(Paragraph("Multimodal Evidence Fusion", styles["SectionTitle"]))
        header = [Paragraph(_para(label), styles["TableHeadDG"]) for label in
                  ("Modality", "Observation", "Contribution", "Reliability / quality", "Relationship")]
        story.append(_make_table([header, *[[Paragraph(_para(value), styles["TableDG"]) for value in row]
                                           for row in fusion_rows]],
                                 [23 * mm, 53 * mm, 26 * mm, 32 * mm, 30 * mm]))
        missing = _first(fusion, "missing_modalities")
        if missing:
            story.append(Paragraph(f"Missing modalities: {_para(missing)}", styles["BodyDG"]))

    story.append(Paragraph("Final Controlled Assessment", styles["SectionTitle"]))
    assessment_card = Table([
        [Paragraph(_para(assessment), styles["AssessmentDG"])],
        [Paragraph(_para(conclusion.get("interpretation") or _summary_text(report)), styles["BodyDG"])],
    ], colWidths=[164 * mm])
    assessment_card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), _assessment_color(assessment)),
        ("BACKGROUND", (0, 1), (-1, 1), PALE),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(assessment_card)
    story.append(_key_value_table([
        ("Assessment source", conclusion.get("source")), ("Basis", conclusion.get("basis")),
        ("Supporting evidence", "; ".join(str(value) for value in _rows(executive.get("major_supporting_indicators"))) or "Not reported"),
        ("Contradicting evidence", "; ".join(str(value) for value in _rows(executive.get("major_contradicting_indicators"))) or "Not reported"),
    ], styles))

    limitations = _rows(report.get("limitations"))
    uncertainty = _rows(report.get("uncertainty"))
    story.append(Paragraph("Uncertainty and Limitations", styles["SectionTitle"]))
    story.append(_key_value_table([
        ("Calibration status", _first(_record(report.get("confidence")), "calibration_status") or "CALIBRATION_NOT_AVAILABLE"),
        ("Uncertainty", _uncertainty_summary(report)),
    ], styles))
    for item in [*uncertainty[:5], *limitations[:8]]:
        story.append(Paragraph("- " + _para(item), styles["BodyDG"]))
    omitted = max(0, len(uncertainty) - 5) + max(0, len(limitations) - 8)
    if omitted:
        story.append(Paragraph(f"{omitted} additional uncertainty/limitation item(s) are retained in the complete JSON and full PDF.", styles["SmallDG"]))

    chain = _record(report.get("chain_of_custody"))
    events = [item for item in _rows(chain.get("events")) if isinstance(item, dict)]
    verification = _record(chain.get("verification"))
    chain_status = str(verification.get("status") or (
        "NOT_RECORDED" if not verification.get("event_count") else
        "VALID" if verification.get("valid") is True else
        "INVALID" if verification.get("valid") is False else "NOT_VERIFIED"
    ))
    story.append(Paragraph("Chain of Custody", styles["SectionTitle"]))
    story.append(Paragraph(
        f"Chain verification: <b>{escape(chain_status)}</b>  |  Events: {_para(verification.get('event_count', len(events)))}  |  Chains checked: {_para(verification.get('chains_checked'))}",
        styles["BodyDG"],
    ))
    story.append(_review_event_table(events, styles, "custody"))
    audit = [item for item in _rows(report.get("audit")) if isinstance(item, dict)]
    if audit:
        story.append(Paragraph("Audit Summary", styles["SectionTitle"]))
        story.append(Paragraph(
            f"{len(audit)} recorded audit events. This review view shows the first and last five when needed; "
            "the complete chronological log remains in the hash-verified JSON snapshot and full PDF.",
            styles["SmallDG"],
        ))
        story.append(_review_event_table(audit, styles, "audit"))

    recommendations = _rows(report.get("recommendations"))
    if recommendations:
        story.append(Paragraph("Recommendations", styles["SectionTitle"]))
        story.extend(Paragraph("- " + _para(item), styles["BodyDG"]) for item in recommendations[:8])
        if len(recommendations) > 8:
            story.append(Paragraph(f"{len(recommendations) - 8} additional recommendations are retained in the complete JSON and full PDF.", styles["SmallDG"]))
    story.append(Paragraph("Review View and Limitations", styles["SectionTitle"]))
    story.append(Paragraph(
        "This concise review view is rendered from the same immutable structured report snapshot as the full PDF and JSON. It omits image pages and may summarize long custody/audit tables; the complete chronology, evidence visualizations and analysis details remain in the full PDF and hash-verified JSON. Recorded scores are source outputs or modality-specific risk indicators and are not calibrated forensic confidence unless explicitly reported. AI outputs are decision-support information, not independent proof or legal conclusions.",
        styles["DisclaimerDG"],
    ))
    return story


def _review_event_table(events: list[dict[str, Any]], styles, kind: str) -> Table | Paragraph:
    if not events:
        return Paragraph(f"No {kind} events were recorded in the report snapshot.", styles["BodyDG"])
    if len(events) > 10:
        omitted = len(events) - 10
        selected = [*events[:5], {
            "timestamp": "—",
            "action": f"{omitted} INTERMEDIATE {kind.upper()} EVENTS OMITTED FROM REVIEW VIEW",
            "actor_name": "—",
            "evidence_id" if kind == "custody" else "resource_id": "—",
            "event_hash" if kind == "custody" else "status": f"{omitted} events retained in complete exports",
        }, *events[-5:]]
    else:
        selected = events
    if kind == "custody":
        labels = ("Timestamp", "Event", "Actor", "Evidence ID", "Description", "Event hash")
        widths = [24 * mm, 24 * mm, 20 * mm, 24 * mm, 45 * mm, 27 * mm]
    else:
        labels = ("Timestamp", "Action", "Actor", "Resource", "Status")
        widths = [36 * mm, 40 * mm, 30 * mm, 42 * mm, 20 * mm]
    rows = [[Paragraph(_para(label), styles["TableHeadDG"]) for label in labels]]
    for event in selected:
        if kind == "custody":
            values = (event.get("timestamp"), event.get("action"), event.get("actor_name") or event.get("actor"),
                      event.get("evidence_id"), _custody_description(event.get("details")), event.get("event_hash"))
        else:
            values = (event.get("timestamp"), event.get("action"), event.get("actor_name"),
                      event.get("resource_id"), event.get("status") or "RECORDED")
        rows.append([Paragraph(_para(value), styles["TableDG"]) for value in values])
    return _make_table(rows, widths)


def _draw_header(canvas: Canvas, doc) -> None:
    width, height = A4
    canvas.saveState()
    canvas.setStrokeColor(LINE)
    canvas.setLineWidth(0.6)
    canvas.line(18 * mm, height - 17 * mm, width - 18 * mm, height - 17 * mm)
    canvas.setFillColor(NAVY)
    canvas.setFont(FONT_BOLD, 7.6)
    canvas.drawString(18 * mm, height - 12 * mm, "DEEPGUARD AI  /  DIGITAL FORENSICS")
    canvas.setFillColor(MUTED)
    canvas.setFont(FONT_REGULAR, 7.1)
    case = _record(getattr(doc, "report_case", {}))
    case_number = str(case.get("case_number") or case.get("case_id") or "Case")
    canvas.drawRightString(width - 18 * mm, height - 12 * mm, f"CASE {case_number}")
    canvas.setStrokeColor(LINE)
    canvas.line(18 * mm, 13 * mm, width - 18 * mm, 13 * mm)
    canvas.setFillColor(MUTED)
    canvas.setFont(FONT_REGULAR, 6.8)
    canvas.drawString(18 * mm, 8.5 * mm, "CONFIDENTIAL - COMPUTATIONAL FINDINGS REQUIRE QUALIFIED INTERPRETATION")
    canvas.restoreState()


class _NumberedCanvas(Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._page_states: list[dict[str, Any]] = []

    def showPage(self):
        self._page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        page_count = len(self._page_states)
        for state in self._page_states:
            self.__dict__.update(state)
            page_number = self._pageNumber
            if page_number > 1:
                self.saveState()
                self.setFillColor(MUTED)
                self.setFont(FONT_BOLD, 7)
                self.drawRightString(A4[0] - 18 * mm, 8.5 * mm, f"Page {page_number} of {page_count}")
                self.restoreState()
            Canvas.showPage(self)
        # Page-state replay restores page drawing state and can also restore
        # stale document metadata. Reapply the report identity after replay.
        self.setTitle(self._report_title)
        self.setAuthor("DeepGuard AI")
        self.setSubject("Multimodal digital forensics report")
        Canvas.save(self)


def _build_pdf_story(report: dict[str, Any], styles, *, audit_mode: str = "full") -> list[Any]:
    case = _record(report.get("case"))
    summary = _record(report.get("executive_summary"))
    analyst = _record(report.get("analyst"))
    assessment = str(summary.get("overall_assessment") or _record(report.get("conclusion")).get("assessment") or "INCONCLUSIVE").upper()
    views = _evidence_views(report)
    story: list[Any] = []

    # Cover page: text branding and restrained document identity.
    story.extend([
        Spacer(1, 23 * mm),
        Paragraph("DEEPGUARD AI", styles["CoverBrand"]),
        Paragraph("MULTIMODAL DIGITAL FORENSICS", styles["CoverSub"]),
        Spacer(1, 10 * mm),
        Table([["", ""]], colWidths=[22 * mm, 142 * mm], rowHeights=[1.4 * mm], style=TableStyle([
            ("BACKGROUND", (0, 0), (0, 0), TEAL), ("BACKGROUND", (1, 0), (1, 0), LINE),
            ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ])),
        Spacer(1, 8 * mm),
        Paragraph("FORENSIC ANALYSIS REPORT", styles["CoverTitle"]),
        Paragraph(_para(case.get("title") or case.get("case_number") or "Case report"), styles["BodyDG"]),
        Spacer(1, 9 * mm),
    ])

    identity_rows = [
        ("Case ID", case.get("case_id")),
        ("Evidence ID", ", ".join(str(item.get("evidence_id")) for item in _rows(report.get("evidence")) if isinstance(item, dict) and item.get("evidence_id")) or "No evidence item recorded"),
        ("Report ID", report.get("report_id")),
        ("Report status", report.get("report_status")),
        ("Analyst", analyst.get("username")),
        ("Report date", report.get("generated_at")),
        ("Case status", case.get("status")),
    ]
    story.append(_key_value_table(identity_rows, styles))
    story.append(Spacer(1, 10 * mm))
    cover_color = _assessment_color(assessment)
    assessment_card = Table([
        [Paragraph("CONTROLLED ASSESSMENT", styles["CardLabelDG"])],
        [Paragraph(_para(assessment), styles["AssessmentDG"])],
        [Paragraph("Assessment source: " + _para(summary.get("assessment_source") or "Not reported"), styles["SmallDG"])],
    ], colWidths=[164 * mm])
    assessment_card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), cover_color),
        ("TEXTCOLOR", (0, 0), (-1, -1), WHITE),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.extend([
        assessment_card,
        Spacer(1, 12 * mm),
        Paragraph("CONFIDENTIAL - FORENSIC ANALYSIS", styles["BrandCaption"]),
        Spacer(1, 2 * mm),
        Paragraph("This report is an investigative aid. Computational results do not independently establish authenticity, manipulation, fraud, intent, or a legal conclusion.", styles["DisclaimerDG"]),
        NextPageTemplate("report"),
        PageBreak(),
    ])

    if audit_mode == "summary":
        story.extend(_summary_review_story(report, styles))
        return story

    story.append(Paragraph("Executive Summary", styles["SectionTitle"]))
    story.append(Paragraph(_para(_summary_text(report)), styles["BodyDG"]))
    summary_pairs = [
        ("Evidence quality", summary.get("evidence_quality")),
        ("Uncertainty", _uncertainty_summary(report)),
        ("Calibration", _first(_record(report.get("confidence")), "calibration_status") or "CALIBRATION_NOT_AVAILABLE"),
        ("Modalities analyzed", _modalities(report)),
        ("Evidence count", summary.get("evidence_examined", len(views))),
        ("Analysis records", summary.get("analysis_records", len(_rows(report.get("analysis"))))),
    ]
    story.append(_key_value_table(summary_pairs, styles))

    story.append(Paragraph("Case Information", styles["SectionTitle"]))
    case_pairs = [("Case ID", case.get("case_id")), ("Case number", case.get("case_number")), ("Title", case.get("title")),
                  ("Description", case.get("description")), ("Analyst", analyst.get("username")), ("Case status", case.get("status")),
                  ("Priority", case.get("priority")), ("Created", case.get("created_at")), ("Updated", case.get("updated_at")),
                  ("Report ID", report.get("report_id")), ("Report status", report.get("report_status")),
                  ("Generated", report.get("generated_at")),
                  ("Report version", report.get("report_version")), ("Software version", report.get("software_version"))]
    story.append(_key_value_table(case_pairs, styles))

    story.append(Paragraph("Evidence Register", styles["SectionTitle"]))
    if views:
        evidence_table = [[Paragraph(_para(item), styles["TableHeadDG"]) for item in ("Evidence ID", "Modality", "Original filename", "Size", "SHA-256", "Status")]]
        for view in views:
            evidence = view["evidence"]
            status = str(evidence.get("status") or "Not recorded").replace("_", " ")
            evidence_table.append([
                Paragraph(_para(evidence.get("evidence_id")), styles["TableDG"]),
                Paragraph(_para(evidence.get("modality")), styles["TableDG"]),
                Paragraph(_para(evidence.get("original_filename")), styles["TableDG"]),
                Paragraph(_para(f"{evidence.get('size_bytes')} bytes" if evidence.get("size_bytes") is not None else None), styles["TableDG"]),
                Paragraph(_para(evidence.get("sha256")), styles["TableDG"]),
                Paragraph(_para(status), styles["TableDG"]),
            ])
        story.append(_make_table(evidence_table, [23 * mm, 18 * mm, 36 * mm, 23 * mm, 43 * mm, 21 * mm]))
    else:
        story.append(Paragraph("No evidence items were recorded for this case snapshot.", styles["BodyDG"]))

    figure_number = 1
    displayed_analysis_ids: set[str] = set()
    for index, view in enumerate(views):
        evidence = view["evidence"]
        analysis = view["analysis"]
        story.append(Paragraph(f"Evidence Examination {index + 1} - {_para(evidence.get('original_filename') or evidence.get('evidence_id'))}", styles["SectionTitle"]))
        evidence_pairs = [
            ("Evidence ID", evidence.get("evidence_id")),
            ("Original filename", evidence.get("original_filename")),
            ("Modality", evidence.get("modality")),
            ("File type", evidence.get("extension")),
            ("MIME type", evidence.get("mime_type")),
            ("File size", f"{evidence.get('size_bytes')} bytes" if evidence.get("size_bytes") is not None else None),
            ("SHA-256", evidence.get("sha256")),
            ("Acquired", evidence.get("acquired_at")),
            ("Analyzed", evidence.get("analyzed_at")),
            ("Preservation status", evidence.get("status")),
            ("Storage identifier", evidence.get("storage_identifier")),
        ]
        story.append(_key_value_table(evidence_pairs, styles))
        if view["figures"]:
            story.append(Paragraph("Original Evidence and Derived Visualizations", styles["SubTitle"]))
            grids, figure_number = _figure_grid(view["figures"], start_number=figure_number)
            story.extend(grids)
        elif str(evidence.get("mime_type") or "").lower().startswith("image/"):
            story.append(Paragraph("An image preview could not be prepared from the preserved original. No substitute image was inserted.", styles["SmallDG"]))

        if analysis:
            if analysis.get("analysis_id"):
                displayed_analysis_ids.add(str(analysis["analysis_id"]))
            story.append(Paragraph(_modality_title(evidence.get("modality")), styles["SubTitle"]))
        metadata = _evidence_metadata(evidence, analysis)
        if metadata:
            story.append(Paragraph("Provenance and File Metadata", styles["SubTitle"]))
            story.append(_key_value_table(metadata, styles))

        if analysis:
            story.append(Paragraph("Analysis Output", styles["SubTitle"]))
            story.append(_key_value_table(_model_rows(analysis), styles))
            quality = _record(_record(analysis.get("normalized")).get("evidence_quality"))
            if quality:
                story.append(Paragraph("Evidence Quality", styles["SubTitle"]))
                quality_pairs = [("Quality level", quality.get("level")), ("Integrity", quality.get("integrity_status")),
                                 ("Coverage", quality.get("analysis_coverage")), ("Explanation", quality.get("explanation"))]
                story.append(_key_value_table(quality_pairs, styles))
            details = _technical_details(analysis)
            if details:
                story.append(Paragraph("Modality Findings and Technical Details", styles["SubTitle"]))
                story.append(_key_value_table(details, styles))
        else:
            story.append(Paragraph("No analysis record is linked to this evidence item in the report snapshot.", styles["BodyDG"]))

    additional_analyses = [
        row for row in _rows(report.get("analysis"))
        if isinstance(row, dict)
        and str(row.get("analysis_type") or "").upper() != "FUSION"
        and str(row.get("analysis_id") or "") not in displayed_analysis_ids
    ]
    if additional_analyses:
        story.append(Paragraph("Additional and Legacy Analysis Records", styles["SectionTitle"]))
        extra_rows = [[Paragraph(_para(label), styles["TableHeadDG"]) for label in
                       ("Analysis type", "Filename", "Prediction", "Recorded score", "Analysis date")]]
        for analysis_row in additional_analyses:
            model_values = dict(_model_rows(analysis_row))
            extra_rows.append([
                Paragraph(_para(analysis_row.get("analysis_type")), styles["TableDG"]),
                Paragraph(_para(analysis_row.get("filename")), styles["TableDG"]),
                Paragraph(_para(model_values.get("Prediction")), styles["TableDG"]),
                Paragraph(_para(model_values.get("Recorded score")), styles["TableDG"]),
                Paragraph(_para(analysis_row.get("created_at")), styles["TableDG"]),
            ])
        story.append(_make_table(extra_rows, [27 * mm, 48 * mm, 36 * mm, 27 * mm, 36 * mm]))

    findings = _finding_rows(report)
    story.append(Paragraph("Forensic Findings", styles["SectionTitle"]))
    if findings:
        rows = [[Paragraph(_para(label), styles["TableHeadDG"]) for label in ("#", "Observation", "Interpretation", "Assessment")]]
        for number, finding in enumerate(findings, 1):
            rows.append([
                Paragraph(str(number), styles["TableDG"]),
                Paragraph(_para(_first(finding, "observation", "finding", "indicator")), styles["TableDG"]),
                Paragraph(_para(_first(finding, "interpretation", "explanation", "context")), styles["TableDG"]),
                Paragraph(_para(_first(finding, "assessment", "effect", "severity")), styles["TableDG"]),
            ])
        story.append(_make_table(rows, [8 * mm, 61 * mm, 68 * mm, 27 * mm]))
    else:
        story.append(Paragraph("No structured findings were reported in the case analyses.", styles["BodyDG"]))
    story.extend(_examiner_review_story(report, styles))

    fusion = _record(report.get("fusion"))
    if fusion and str(fusion.get("status") or "").upper() not in {"NOT_AVAILABLE", "NOT_REPORTED"}:
        story.append(Paragraph("Multimodal Evidence Fusion", styles["SectionTitle"]))
        modality_rows = _fusion_modality_rows(fusion)
        if modality_rows:
            table_rows = [[Paragraph(_para(label), styles["TableHeadDG"]) for label in
                           ("Modality", "Observation", "Contribution", "Reliability / quality", "Relationship")]]
            table_rows.extend([[Paragraph(_para(value), styles["TableDG"]) for value in row] for row in modality_rows])
            story.append(_make_table(table_rows, [23 * mm, 60 * mm, 30 * mm, 34 * mm, 27 * mm]))
        missing_modalities = _first(fusion, "missing_modalities")
        if missing_modalities:
            story.append(Paragraph(f"Missing modalities: {_para(missing_modalities)}", styles["BodyDG"]))
        story.append(_key_value_table(_flatten_details(fusion, limit=32), styles))

    conclusion = _record(report.get("conclusion"))
    story.append(Paragraph("Final Controlled Assessment", styles["SectionTitle"]))
    final_assessment = str(conclusion.get("assessment") or assessment).upper()
    final_card = Table([[Paragraph(_para(final_assessment), styles["AssessmentDG"])],
                        [Paragraph(_para(conclusion.get("interpretation")), styles["BodyDG"])]] , colWidths=[164 * mm])
    final_card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), _assessment_color(final_assessment)),
        ("BACKGROUND", (0, 1), (-1, 1), PALE),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(final_card)
    assessment_pairs = [
        ("Assessment source", conclusion.get("source")),
        ("Basis", conclusion.get("basis")),
        ("Supporting evidence", "; ".join(str(value) for value in _rows(_record(report.get("executive_summary")).get("major_supporting_indicators"))) or "Not reported"),
        ("Contradicting evidence", "; ".join(str(value) for value in _rows(_record(report.get("executive_summary")).get("major_contradicting_indicators"))) or "Not reported"),
    ]
    story.append(_key_value_table(assessment_pairs, styles))

    confidence = _record(report.get("confidence"))
    story.append(Paragraph("Uncertainty and Limitations", styles["SectionTitle"]))
    uncertainty_pairs = [
        ("Calibration status", confidence.get("calibration_status")),
        ("Confidence status", confidence.get("status")),
        ("Uncertainty status", _uncertainty_summary(report)),
    ]
    story.append(_key_value_table(uncertainty_pairs, styles))
    uncertainty_factors = _rows(report.get("uncertainty"))
    if uncertainty_factors:
        story.append(Paragraph("Uncertainty factors", styles["SubTitle"]))
        story.extend(Paragraph("- " + _para(item), styles["BodyDG"]) for item in uncertainty_factors)
    limitations = _rows(report.get("limitations"))
    if limitations:
        story.append(Paragraph("Limitations", styles["SubTitle"]))
        story.extend(Paragraph("- " + _para(item), styles["BodyDG"]) for item in limitations)

    chain = _record(report.get("chain_of_custody"))
    events = _rows(chain.get("events"))
    verification = _record(chain.get("verification"))
    story.append(Paragraph("Chain of Custody", styles["SectionTitle"]))
    status = str(verification.get("status") or (
        "NOT_RECORDED" if not verification.get("event_count") else
        "VALID" if verification.get("valid") is True else
        "INVALID" if verification.get("valid") is False else "NOT_VERIFIED"
    ))
    story.append(Paragraph(f"Chain verification: <b>{escape(status)}</b>  |  Events: {_para(verification.get('event_count', len(events)))}  |  Chains checked: {_para(verification.get('chains_checked'))}", styles["BodyDG"]))
    if events:
        event_rows = [[Paragraph(_para(label), styles["TableHeadDG"]) for label in ("Timestamp", "Event", "Actor", "Evidence ID", "Description", "Event hash")]]
        for event in events:
            event = _record(event)
            event_rows.append([
                Paragraph(_para(event.get("timestamp")), styles["TableDG"]),
                Paragraph(_para(event.get("action")), styles["TableDG"]),
                Paragraph(_para(event.get("actor_name") or event.get("actor")), styles["TableDG"]),
                Paragraph(_para(event.get("evidence_id")), styles["TableDG"]),
                Paragraph(_para(_custody_description(event.get("details"))), styles["TableDG"]),
                Paragraph(_para(event.get("event_hash")), styles["TableDG"]),
            ])
        story.append(_make_table(event_rows, [24 * mm, 23 * mm, 20 * mm, 25 * mm, 49 * mm, 27 * mm]))
    else:
        story.append(Paragraph("No custody events were recorded in the report snapshot.", styles["BodyDG"]))

    audit = _rows(report.get("audit"))
    if audit:
        story.append(PageBreakIfNotEmpty())
        story.append(Paragraph("Audit Summary", styles["SectionTitle"]))
        audit_rows_to_render = audit
        if audit_mode == "summary" and len(audit) > 10:
            story.append(Paragraph(
                f"{len(audit)} recorded events. This review view shows the first and last five; "
                "the complete chronological log remains in the hash-verified JSON snapshot and full PDF.",
                styles["SmallDG"],
            ))
            audit_rows_to_render = [
                *audit[:5],
                {
                    "timestamp": "—",
                    "action": "INTERMEDIATE EVENTS OMITTED FROM REVIEW VIEW",
                    "actor_name": "—",
                    "resource_id": "—",
                    "status": f"{len(audit) - 10} events retained in complete exports",
                },
                *audit[-5:],
            ]
        else:
            story.append(Paragraph(f"{len(audit)} recorded audit events, listed chronologically.", styles["SmallDG"]))
        audit_header = [Paragraph(_para(label), styles["TableHeadDG"]) for label in ("Timestamp", "Action", "Actor", "Resource", "Status")]
        audit_widths = [36 * mm, 40 * mm, 30 * mm, 42 * mm, 20 * mm]
        # Keep chunks conservative so long UUIDs or wrapped action names do not
        # force a continuation page without a fresh visible column header.
        for offset in range(0, len(audit_rows_to_render), 14):
            if offset:
                story.append(PageBreakIfNotEmpty())
            audit_rows = []
            for entry in audit_rows_to_render[offset:offset + 14]:
                entry = _record(entry)
                audit_rows.append([Paragraph(_para(entry.get("timestamp")), styles["TableDG"]),
                                   Paragraph(_para(entry.get("action")), styles["TableDG"]),
                                   Paragraph(_para(entry.get("actor_name")), styles["TableDG"]),
                                   Paragraph(_para(entry.get("resource_id")), styles["TableDG"]),
                                   Paragraph(_para(entry.get("status") or "RECORDED"), styles["TableDG"])])
            story.append(KeepTogether([
                _make_table([audit_header], audit_widths),
                _make_table(audit_rows, audit_widths, header=False),
            ]))

    recommendations = _rows(report.get("recommendations"))
    if recommendations:
        story.append(Paragraph("Recommendations", styles["SectionTitle"]))
        story.extend(Paragraph("- " + _para(item), styles["BodyDG"]) for item in recommendations)

    story.append(Paragraph("Report Integrity and Method", styles["SectionTitle"]))
    story.append(Paragraph(
        "This document is rendered from the same immutable structured report snapshot as the JSON export. Recorded scores are source outputs or modality-specific risk indicators and are not calibrated forensic confidence unless explicitly reported. Model outputs are decision-support information; heuristic forensic indicators are not independent proof. Calibration may be unavailable, results depend on evidence quality, and qualified expert review may be required.",
        styles["DisclaimerDG"],
    ))
    return story


def _validate_pdf_snapshot(report: dict[str, Any], pdf_content: bytes) -> None:
    try:
        reader = PdfReader(io.BytesIO(pdf_content), strict=True)
        if not reader.pages:
            raise ValueError("PDF has no pages")
        extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as exc:
        logger.exception("Generated forensic PDF failed readability validation")
        raise ValueError("The generated forensic PDF could not be read back for consistency validation.") from exc
    compact = re.sub(r"\s+", "", extracted).casefold()
    required = [
        _record(report.get("case")).get("case_id"),
        report.get("report_id"),
        report.get("report_status"),
        _record(report.get("executive_summary")).get("overall_assessment"),
    ]
    for evidence in _rows(report.get("evidence")):
        if isinstance(evidence, dict):
            required.extend((evidence.get("evidence_id"), evidence.get("sha256")))
    for analysis in _rows(report.get("analysis")):
        if isinstance(analysis, dict) and str(analysis.get("analysis_type") or "").upper() != "FUSION":
            model_values = dict(_model_rows(analysis))
            required.extend((model_values.get("Prediction"), model_values.get("Recorded score")))
    for finding in _finding_rows(report):
        required.append(_first(finding, "observation", "finding", "indicator"))
    for value in required:
        if value is not None and re.sub(r"\s+", "", str(value)).casefold() not in compact:
            logger.error("Rendered PDF consistency check failed for report field %s", str(value)[:100])
            raise ValueError("The rendered forensic PDF does not match its JSON report snapshot.")
    verification = _record(_record(report.get("chain_of_custody")).get("verification"))
    chain_status = str(verification.get("status") or (
        "NOT_RECORDED" if not verification.get("event_count") else
        "VALID" if verification.get("valid") is True else
        "INVALID" if verification.get("valid") is False else "NOT_VERIFIED"
    ))
    if chain_status == "VALID" and "chainverification:valid" not in compact:
        logger.error("Rendered PDF chain status did not match the JSON report snapshot")
        raise ValueError("The rendered forensic PDF does not match its JSON report snapshot.")
    if chain_status == "INVALID" and "chainverification:invalid" not in compact:
        logger.error("Rendered PDF chain status did not match the JSON report snapshot")
        raise ValueError("The rendered forensic PDF does not match its JSON report snapshot.")


def create_pdf(report: dict[str, Any], *, audit_mode: str = "full") -> bytes:
    """Render a searchable, paginated A4 report from the supplied snapshot.

    ``summary`` creates a concise review document from the same snapshot,
    retaining evidence identities, hashes, findings and controlled assessment
    while summarizing large event tables and omitting detailed image pages.
    """
    if audit_mode not in {"full", "summary"}:
        raise ValueError("audit_mode must be 'full' or 'summary'.")
    styles = _styles()
    buffer = io.BytesIO()
    page_width, page_height = A4
    left = right = 18 * mm
    body_frame = Frame(left, 19 * mm, page_width - left - right, page_height - 43 * mm, id="report-body", showBoundary=0)
    cover_frame = Frame(23 * mm, 20 * mm, page_width - 46 * mm, page_height - 40 * mm, id="cover-body", showBoundary=0)
    doc = BaseDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=left,
        rightMargin=right,
        topMargin=25 * mm,
        bottomMargin=19 * mm,
        pageCompression=1,
    )
    doc.report_case = _record(report.get("case"))
    doc.addPageTemplates([
        PageTemplate(id="cover", frames=[cover_frame]),
        PageTemplate(id="report", frames=[body_frame], onPage=_draw_header),
    ])
    def canvas_factory(*args, **kwargs):
        canvas = _NumberedCanvas(*args, **kwargs)
        case = _record(report.get("case"))
        canvas._report_title = f"DeepGuard AI Forensic Report - {case.get('case_number') or report.get('report_id') or 'Case'}"
        canvas.setTitle(canvas._report_title)
        canvas.setAuthor("DeepGuard AI")
        canvas.setSubject("Multimodal digital forensics report")
        return canvas
    doc.build(_build_pdf_story(report, styles, audit_mode=audit_mode), canvasmaker=canvas_factory)
    content = buffer.getvalue()
    _validate_pdf_snapshot(report, content)
    return content


def _html_table(pairs: list[tuple[str, Any]]) -> str:
    if not pairs:
        return ""
    rows = "".join(
        f"<tr><th scope=\"row\">{html.escape(_short_label(label))}</th><td>{html.escape(_display(value))}</td></tr>"
        for label, value in pairs
    )
    return f"<table class=\"facts\"><tbody>{rows}</tbody></table>"


def _html_details_table(rows: list[tuple[str, str]]) -> str:
    return _html_table(rows)


def _redacted_html_snapshot(value: Any, *, key: str = "") -> Any:
    """Keep the HTML appendix useful without revealing private storage paths."""
    normalized_key = key.casefold()
    if normalized_key in {"visual_artifacts", "storage"} or any(part in normalized_key for part in _PRIVATE_PATH_KEYS):
        return "Internal storage reference omitted from the HTML presentation."
    if isinstance(value, dict):
        return {str(child_key): _redacted_html_snapshot(child, key=str(child_key)) for child_key, child in value.items()}
    if isinstance(value, list):
        return [_redacted_html_snapshot(child, key=key) for child in value]
    if isinstance(value, str) and value.replace(chr(92), "/").startswith(("storage/", "originals/", "working/")):
        return "Internal storage reference omitted from the HTML presentation."
    if isinstance(value, str) and len(value) > 2 and value[1] == ":" and value[2] in {"/", chr(92)}:
        return "Internal storage reference omitted from the HTML presentation."
    return value


def render_html_report(report: dict[str, Any]) -> bytes:
    """Render the same report sections and verified case-owned figures as HTML."""
    case = _record(report.get("case"))
    analyst = _record(report.get("analyst"))
    summary = _record(report.get("executive_summary"))
    conclusion = _record(report.get("conclusion"))
    assessment = str(summary.get("overall_assessment") or conclusion.get("assessment") or "INCONCLUSIVE").upper()
    views = _evidence_views(report)
    figure_number = 1
    displayed_analysis_ids: set[str] = set()
    evidence_sections: list[str] = []
    for index, view in enumerate(views, 1):
        evidence = view["evidence"]
        analysis = view["analysis"]
        if analysis and analysis.get("analysis_id"):
            displayed_analysis_ids.add(str(analysis["analysis_id"]))
        figure_html = []
        for figure in view["figures"]:
            encoded = base64.b64encode(figure.content).decode("ascii")
            figure_html.append(
                f'<figure><img loading="lazy" src="data:{figure.mime_type};base64,{encoded}" alt="{html.escape(figure.label)}">'
                f"<figcaption>Figure {figure_number}. {html.escape(figure.caption)}</figcaption></figure>"
            )
            figure_number += 1
        metadata = _evidence_metadata(evidence, analysis)
        evidence_table = _html_table([
            ("Evidence ID", evidence.get("evidence_id")),
            ("Modality", evidence.get("modality")),
            ("Original filename", evidence.get("original_filename")),
            ("File type", evidence.get("extension")),
            ("MIME type", evidence.get("mime_type")),
            ("File size", f"{evidence.get('size_bytes')} bytes" if evidence.get("size_bytes") is not None else None),
            ("SHA-256", evidence.get("sha256")),
            ("Acquired", evidence.get("acquired_at")),
            ("Analyzed", evidence.get("analyzed_at")),
            ("Preservation status", evidence.get("status")),
            ("Storage identifier", evidence.get("storage_identifier")),
        ])
        figure_block = f"<div class=\"figure-grid\">{''.join(figure_html)}</div>" if figure_html else ""
        metadata_block = f"<h3>Provenance and file metadata</h3>{_html_table(metadata)}" if metadata else ""
        modality_block = f"<h3>{html.escape(_modality_title(evidence.get('modality')))}</h3>" if analysis else ""
        technical_details = _technical_details(analysis)
        technical_block = f"<h3>Modality findings and technical details</h3>{_html_details_table(technical_details)}" if analysis and technical_details else ""
        model_block = (
            f"<h3>Analysis output</h3>{_html_table(_model_rows(analysis))}"
            if analysis else "<p>No analysis record is linked to this evidence item in the report snapshot.</p>"
        )
        evidence_sections.append(
            f"<section><p class=\"eyebrow\">Evidence examination {index}</p>"
            f"<h2>{html.escape(str(evidence.get('original_filename') or evidence.get('evidence_id') or 'Evidence'))}</h2>"
            f"{evidence_table}{figure_block}{modality_block}{metadata_block}{model_block}{technical_block}</section>"
        )

    additional_analyses = [
        row for row in _rows(report.get("analysis"))
        if isinstance(row, dict)
        and str(row.get("analysis_type") or "").upper() != "FUSION"
        and str(row.get("analysis_id") or "") not in displayed_analysis_ids
    ]
    additional_analysis_section = ""
    if additional_analyses:
        rows = []
        for analysis_row in additional_analyses:
            model_values = dict(_model_rows(analysis_row))
            rows.append([
                analysis_row.get("analysis_type"), analysis_row.get("filename"),
                model_values.get("Prediction"), model_values.get("Recorded score"),
                analysis_row.get("created_at"),
            ])
        body = "".join("<tr>" + "".join(f"<td>{html.escape(_display(value))}</td>" for value in row) + "</tr>" for row in rows)
        additional_analysis_section = (
            "<section><h2>Additional and legacy analysis records</h2>"
            "<table class=\"data\"><thead><tr><th>Analysis type</th><th>Filename</th><th>Prediction</th><th>Recorded score</th><th>Analysis date</th></tr></thead>"
            f"<tbody>{body}</tbody></table></section>"
        )

    finding_rows = []
    for number, item in enumerate(_finding_rows(report), 1):
        finding_rows.append(
            "<tr>" + "".join(f"<td>{html.escape(_display(value))}</td>" for value in (
                number, _first(item, "observation", "finding", "indicator"),
                _first(item, "interpretation", "explanation", "context"),
                _first(item, "assessment", "effect", "severity"),
            )) + "</tr>"
        )
    finding_section = (
        "<section><h2>Forensic findings</h2><table class=\"data\"><thead><tr><th>#</th><th>Observation</th><th>Interpretation</th><th>Assessment</th></tr></thead><tbody>" + "".join(finding_rows) + "</tbody></table></section>"
        if finding_rows else "<section><h2>Forensic findings</h2><p>No structured findings were reported in the case analyses.</p></section>"
    )
    examiner_review_section = _examiner_review_html(report)

    evidence_register = []
    for view in views:
        item = view["evidence"]
        evidence_register.append("<tr>" + "".join(f"<td>{html.escape(_display(value))}</td>" for value in (
            item.get("evidence_id"), item.get("modality"), item.get("original_filename"),
            f"{item.get('size_bytes')} bytes" if item.get("size_bytes") is not None else None,
            item.get("sha256"), item.get("status"),
        )) + "</tr>")

    chain = _record(report.get("chain_of_custody"))
    verification = _record(chain.get("verification"))
    chain_status = str(verification.get("status") or (
        "NOT_RECORDED" if not verification.get("event_count") else
        "VALID" if verification.get("valid") is True else
        "INVALID" if verification.get("valid") is False else "NOT_VERIFIED"
    ))
    event_rows = []
    for event in _rows(chain.get("events")):
        event = _record(event)
        event_rows.append("<tr>" + "".join(f"<td>{html.escape(_display(value))}</td>" for value in (
            event.get("timestamp"), event.get("action"), event.get("actor_name") or event.get("actor"),
            event.get("evidence_id"), _custody_description(event.get("details")), event.get("event_hash"),
        )) + "</tr>")
    chain_body = (
        "<table class=\"data\"><thead><tr><th>Timestamp</th><th>Event</th><th>Actor</th><th>Evidence ID</th><th>Description</th><th>Event hash</th></tr></thead><tbody>" + "".join(event_rows) + "</tbody></table>"
        if event_rows else "<p>No custody events were recorded in the report snapshot.</p>"
    )

    audit_rows = []
    for entry in _rows(report.get("audit")):
        entry = _record(entry)
        audit_rows.append("<tr>" + "".join(f"<td>{html.escape(_display(value))}</td>" for value in (
            entry.get("timestamp"), entry.get("action"), entry.get("actor_name"), entry.get("resource_id"), entry.get("status") or "RECORDED",
        )) + "</tr>")
    audit_section = (
        "<section><h2>Audit summary</h2><table class=\"data\"><thead><tr><th>Timestamp</th><th>Action</th><th>Actor</th><th>Resource</th><th>Status</th></tr></thead><tbody>" + "".join(audit_rows) + "</tbody></table></section>"
        if audit_rows else ""
    )

    fusion = _record(report.get("fusion"))
    fusion_section = ""
    if fusion and str(fusion.get("status") or "").upper() not in {"NOT_AVAILABLE", "NOT_REPORTED"}:
        modality_rows = _fusion_modality_rows(fusion)
        fusion_table = ""
        if modality_rows:
            fusion_table = (
                "<table class=\"data\"><thead><tr><th>Modality</th><th>Observation</th><th>Contribution</th><th>Reliability / quality</th><th>Relationship</th></tr></thead><tbody>"
                + "".join("<tr>" + "".join(f"<td>{html.escape(_display(value))}</td>" for value in row) + "</tr>" for row in modality_rows)
                + "</tbody></table>"
            )
        fusion_section = f"<section><h2>Multimodal evidence fusion</h2>{fusion_table}{_html_details_table(_flatten_details(fusion, limit=32))}</section>"
        missing_modalities = _first(fusion, "missing_modalities")
        if missing_modalities:
            fusion_section = fusion_section.replace(
                "</h2>",
                f"</h2><p><strong>Missing modalities:</strong> {html.escape(_display(missing_modalities))}</p>",
                1,
            )
    limitations = _rows(report.get("limitations"))
    recommendations = _rows(report.get("recommendations"))
    overall_summary = [
        ("Evidence quality", summary.get("evidence_quality")),
        ("Uncertainty", _uncertainty_summary(report)),
        ("Calibration", _first(_record(report.get("confidence")), "calibration_status") or "CALIBRATION_NOT_AVAILABLE"),
        ("Modalities analyzed", _modalities(report)),
        ("Evidence count", summary.get("evidence_examined", len(views))),
        ("Analysis records", summary.get("analysis_records", len(_rows(report.get("analysis"))))),
    ]
    case_info = [("Case ID", case.get("case_id")), ("Case number", case.get("case_number")), ("Title", case.get("title")),
                 ("Description", case.get("description")), ("Analyst", analyst.get("username")), ("Case status", case.get("status")),
                 ("Priority", case.get("priority")), ("Created", case.get("created_at")), ("Updated", case.get("updated_at")),
                  ("Report ID", report.get("report_id")), ("Report status", report.get("report_status")),
                  ("Generated", report.get("generated_at")), ("Report version", report.get("report_version")),
                 ("Software version", report.get("software_version"))]
    limitations_html = "".join(f"<li>{html.escape(_display(item))}</li>" for item in limitations)
    uncertainty_html = html.escape(_uncertainty_summary(report))
    uncertainty_factors_html = "".join(
        f"<li>{html.escape(_display(item))}</li>" for item in _rows(report.get("uncertainty"))
    )
    recommendations_html = "".join(f"<li>{html.escape(_display(item))}</li>" for item in recommendations)
    compact_json = html.escape(json.dumps(_redacted_html_snapshot(report), ensure_ascii=False, sort_keys=True, indent=2, default=str))
    assessment_css = "#" + _assessment_color(assessment).hexval()[2:]
    document = f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light"><title>DeepGuard AI forensic report - {html.escape(str(case.get('case_number') or 'Case'))}</title>
<style>
:root{{--navy:#14283f;--ink:#1f2f40;--muted:#667789;--teal:#147d78;--line:#d8e0e7;--paper:#fff;--canvas:#eef2f5;--amber:#a96712;--red:#a43e42;--green:#317458;}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--canvas);color:var(--ink);font:14px/1.55 "Segoe UI",Arial,sans-serif}}main{{max-width:1040px;margin:30px auto;padding:0 22px}}header,section{{background:var(--paper);border:1px solid var(--line);border-radius:10px;padding:25px;margin:0 0 16px}}header{{border-top:5px solid var(--teal);padding:30px}}.eyebrow{{color:var(--teal);font-size:11px;font-weight:700;letter-spacing:.12em;text-transform:uppercase}}h1{{color:var(--navy);font-size:27px;line-height:1.2;margin:8px 0}}h2{{color:var(--navy);font-size:18px;margin:0 0 14px}}h3{{color:var(--teal);font-size:13px;margin:18px 0 8px}}p{{margin:6px 0}}.assessment{{display:inline-block;background:{assessment_css};color:#fff;border-radius:5px;font-weight:700;letter-spacing:.04em;padding:9px 13px;margin:12px 0}}.facts,.data{{border-collapse:collapse;width:100%;table-layout:fixed;margin:10px 0 0}}.facts th,.facts td,.data th,.data td{{border:1px solid var(--line);padding:8px 9px;text-align:left;vertical-align:top;overflow-wrap:anywhere;word-break:break-word}}.facts th{{width:28%;background:#f4f6f8;color:var(--muted);font-size:12px}}.data th{{background:var(--navy);color:#fff;font-size:11px}}.data td{{font-size:12px}}.data tbody tr:nth-child(even){{background:#f6f8fa}}.data thead{{display:table-header-group}}.figure-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin-top:16px}}figure{{margin:0;border:1px solid var(--line);border-radius:7px;padding:9px;break-inside:avoid}}figure img{{display:block;width:100%;height:230px;object-fit:contain;background:#f4f6f8}}figcaption{{font-size:12px;color:var(--muted);padding:8px 2px 1px;overflow-wrap:anywhere}}.notice{{border-left:3px solid var(--teal);padding:10px 13px;background:#f5f8f9;color:var(--muted)}}ul{{margin:5px 0;padding-left:21px}}li{{margin:5px 0}}details{{background:#fff;border:1px solid var(--line);border-radius:8px;padding:15px 20px;margin-bottom:20px}}summary{{cursor:pointer;color:var(--navy);font-weight:700}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#f6f8fa;padding:14px;border-radius:6px;font:11px/1.5 Consolas,monospace;max-height:75vh;overflow:auto}}footer{{color:var(--muted);text-align:center;font-size:11px;padding:12px}}@media(max-width:680px){{main{{margin:12px auto;padding:0 10px}}header,section{{padding:18px}}.figure-grid{{grid-template-columns:1fr}}figure img{{height:auto;max-height:340px}}}}@media print{{body{{background:#fff}}main{{max-width:none;margin:0;padding:0}}header,section{{border-radius:0;box-shadow:none;break-inside:auto}}.figure-grid{{grid-template-columns:repeat(2,minmax(0,1fr))}}figure{{break-inside:avoid}}details{{border:0;padding:0}}details>summary{{display:none}}details:not([open])>*:not(summary){{display:block}}}}
</style></head><body><main>
<header><div class="eyebrow">DeepGuard AI | Confidential investigative material</div><h1>Forensic Analysis Report</h1><p><strong>{html.escape(str(case.get('title') or 'Case'))}</strong> - {html.escape(str(case.get('case_number') or ''))}</p><div class="assessment">{html.escape(assessment)}</div><div class="notice">{html.escape(_summary_text(report))}</div></header>
<section><h2>Executive summary</h2>{_html_table(overall_summary)}</section>
<section><h2>Case information</h2>{_html_table(case_info)}</section>
<section><h2>Evidence register</h2>{('<table class="data"><thead><tr><th>Evidence ID</th><th>Modality</th><th>Original filename</th><th>File size</th><th>SHA-256</th><th>Status</th></tr></thead><tbody>' + ''.join(evidence_register) + '</tbody></table>') if evidence_register else '<p>No evidence items were recorded for this case snapshot.</p>'}</section>
{''.join(evidence_sections)}
{additional_analysis_section}
{finding_section}
{examiner_review_section}
{fusion_section}
<section><h2>Final controlled assessment</h2><div class="assessment">{html.escape(str(conclusion.get('assessment') or assessment))}</div>{_html_table([('Assessment source', conclusion.get('source')), ('Reasoning', conclusion.get('interpretation')), ('Basis', conclusion.get('basis')), ('Supporting evidence', '; '.join(str(x) for x in _rows(summary.get('major_supporting_indicators'))) or 'Not reported'), ('Contradicting evidence', '; '.join(str(x) for x in _rows(summary.get('major_contradicting_indicators'))) or 'Not reported')])}</section>
<section><h2>Uncertainty and limitations</h2>{_html_table([('Calibration status', _first(_record(report.get('confidence')), 'calibration_status')), ('Confidence status', _first(_record(report.get('confidence')), 'status')), ('Uncertainty status', uncertainty_html)])}{('<h3>Uncertainty factors</h3><ul>' + uncertainty_factors_html + '</ul>') if uncertainty_factors_html else ''}{('<h3>Limitations</h3><ul>' + limitations_html + '</ul>') if limitations_html else ''}</section>
{('<section><h2>Chain of custody</h2><p><strong>Chain verification: ' + html.escape(chain_status) + '</strong> | Events: ' + html.escape(_display(verification.get('event_count', len(event_rows)))) + ' | Chains checked: ' + html.escape(_display(verification.get('chains_checked'))) + '</p>' + chain_body + '</section>')}
{audit_section}
{('<section><h2>Recommendations</h2><ul>' + recommendations_html + '</ul></section>') if recommendations_html else ''}
<section><h2>Interpretation notice</h2><p class="notice">AI outputs are decision-support information. Heuristic forensic indicators are not independent proof. Calibration may be unavailable, results depend on evidence quality, and qualified human or expert review may be required. This system does not independently establish authenticity, manipulation, fraud, intent, or legal conclusions.</p><p class="eyebrow">Report version {html.escape(_display(report.get('report_version')))} | Software version {html.escape(_display(report.get('software_version')))} | Generated {html.escape(_display(report.get('generated_at')))}</p></section>
<details><summary>Complete machine-readable report snapshot</summary><pre>{compact_json}</pre></details>
<footer>CONFIDENTIAL - DeepGuard AI - Page is generated from the verified JSON report snapshot</footer></main></body></html>'''
    return document.encode("utf-8")
