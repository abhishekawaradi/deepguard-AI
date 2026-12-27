"""Rights-aware local calibration manifest loading and offline workflow."""

from __future__ import annotations

import hashlib
import json
import math
import platform
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import torch
from PIL import Image, UnidentifiedImageError

from ai_engine.calibration.core import (
    ARTIFACT_SCHEMA_VERSION,
    MAX_ARTIFACT_BYTES,
    METHOD,
    MODEL_IDENTIFIER,
    atomic_write_json,
    checkpoint_sha256,
    compute_classification_metrics,
    data_sufficiency_issue,
    fit_temperature,
    inspect_calibration_artifact,
    preprocessing_version,
    _verify_calibration_artifact_signature,
    utc_timestamp,
)


class ManifestError(ValueError):
    """A dataset manifest cannot be used for defensible calibration."""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_timestamp(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"Manifest field '{label}' is required.")
    try:
        datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ManifestError(f"Manifest field '{label}' must be an ISO-8601 timestamp or date.") from exc
    return value.strip()


def load_dataset_manifest(
    manifest_path: Path,
    dataset_root: Path,
    *,
    class_names: Sequence[str],
) -> dict[str, Any]:
    """Validate a JSON image manifest and every listed file before inference.

    Record paths are resolved under the explicitly supplied dataset root. A
    symlink or `..` entry that escapes that root is rejected.
    """
    manifest_path = Path(manifest_path).expanduser().resolve(strict=True)
    dataset_root = Path(dataset_root).expanduser().resolve(strict=True)
    if not dataset_root.is_dir() or not manifest_path.is_file():
        raise ManifestError("Dataset root must be a directory.")
    with manifest_path.open("rb") as source:
        raw_bytes = source.read(10_000_001)
    if len(raw_bytes) > 10_000_000:
        raise ManifestError("Dataset manifest exceeds the 10 MB size limit.")
    try:
        manifest = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ManifestError("Dataset manifest must be valid UTF-8 JSON.") from exc
    if not isinstance(manifest, dict):
        raise ManifestError("Dataset manifest must contain a JSON object.")

    for field in ("dataset_id", "split_id"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            raise ManifestError(f"Manifest field '{field}' is required.")
    if manifest.get("rights_status") != "VERIFIED":
        raise ManifestError("Dataset rights must be reviewed and marked rights_status=VERIFIED before fitting or evaluation.")
    rights_reference = manifest.get("rights_reference")
    if not isinstance(rights_reference, str) or not rights_reference.strip():
        raise ManifestError("A dataset license, consent, or authoritative rights reference is required.")
    rights_verified_by = manifest.get("rights_verified_by")
    if not isinstance(rights_verified_by, str) or not rights_verified_by.strip():
        raise ManifestError("Record the person who verified dataset rights.")
    rights_verified_at = _validate_timestamp(manifest.get("rights_verified_at"), "rights_verified_at")

    records = manifest.get("records")
    if not isinstance(records, list) or len(records) < 2:
        raise ManifestError("Manifest must contain at least two labeled image records.")
    names = list(class_names)
    if names != ["fake", "real"]:
        raise ManifestError("The active image model must declare the class order ['fake', 'real'].")
    counts = {name: 0 for name in names}
    seen_hashes: set[str] = set()
    seen_paths: set[Path] = set()
    clean_records: list[dict[str, Any]] = []

    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ManifestError(f"Record {index + 1} must be a JSON object.")
        relative = record.get("path")
        label = record.get("label")
        source_id = record.get("source_id")
        if not isinstance(relative, str) or not relative.strip() or "\x00" in relative:
            raise ManifestError(f"Record {index + 1} has no safe relative image path.")
        if not isinstance(label, str) or label not in names:
            raise ManifestError(f"Record {index + 1} label must be exactly 'fake' or 'real'.")
        if not isinstance(source_id, str) or not source_id.strip():
            raise ManifestError(f"Record {index + 1} requires a source_id for leakage checks.")
        candidate = Path(relative)
        if candidate.is_absolute():
            raise ManifestError(f"Record {index + 1} must use a path relative to the dataset root.")
        else:
            try:
                resolved = (dataset_root / candidate).resolve(strict=False)
            except (OSError, RuntimeError) as exc:
                raise ManifestError(f"Record {index + 1} has an invalid image path.") from exc
        try:
            resolved.relative_to(dataset_root)
        except ValueError as exc:
            raise ManifestError(f"Record {index + 1} resolves outside the dataset root.") from exc
        if not resolved.is_file():
            raise ManifestError(f"Record {index + 1} does not reference a regular image file.")
        if resolved in seen_paths:
            raise ManifestError(f"Duplicate image path found in manifest: record {index + 1}.")
        seen_paths.add(resolved)
        digest = _sha256_file(resolved)
        if digest in seen_hashes:
            raise ManifestError(f"Duplicate image content found in manifest: record {index + 1}.")
        seen_hashes.add(digest)
        try:
            with Image.open(resolved) as image:
                image.verify()
            with Image.open(resolved) as image:
                image.convert("RGB").load()
        except (OSError, UnidentifiedImageError, ValueError) as exc:
            raise ManifestError(f"Record {index + 1} is not a readable image.") from exc
        counts[label] += 1
        clean_records.append({
            "path": resolved,
            "label": label,
            "source_id": source_id.strip(),
            "sha256": digest,
        })

    if any(counts[name] == 0 for name in names):
        raise ManifestError("Manifest must include at least one sample from each class.")
    return {
        "dataset_id": manifest["dataset_id"].strip(),
        "split_id": manifest["split_id"].strip(),
        "rights_status": "VERIFIED",
        "rights_reference": rights_reference.strip(),
        "rights_verified_by": rights_verified_by.strip(),
        "rights_verified_at": rights_verified_at,
        "manifest_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "sample_count": len(clean_records),
        "class_distribution": counts,
        "source_ids": sorted({row["source_id"] for row in clean_records}),
        "sample_sha256": [
            {"sha256": row["sha256"], "label": row["label"], "source_id": row["source_id"]}
            for row in clean_records
        ],
        "records": clean_records,
    }


def _collect_logits(classifier: Any, dataset: dict[str, Any]) -> tuple[list[list[float]], list[int]]:
    logits: list[list[float]] = []
    labels: list[int] = []
    class_indexes = {name: index for index, name in enumerate(classifier.class_names)}
    for record in dataset["records"]:
        output = classifier.predict_logits(record["path"])
        if not isinstance(output, list) or len(output) != len(class_indexes):
            raise RuntimeError("Image classifier returned an incompatible logits vector.")
        if any(not isinstance(value, (int, float)) or not math.isfinite(float(value)) for value in output):
            raise RuntimeError("Image classifier returned non-finite logits.")
        logits.append([float(value) for value in output])
        labels.append(class_indexes[record["label"]])
    return logits, labels


def _data_summary(dataset: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in dataset.items() if key != "records"}


def _assert_disjoint_splits(left: dict[str, Any], right: dict[str, Any], label: str) -> None:
    if left["split_id"] == right["split_id"]:
        raise ManifestError(f"{label} manifests must use different split IDs.")
    left_sources = {value.casefold() for value in left["source_ids"]}
    right_sources = {value.casefold() for value in right["source_ids"]}
    if left_sources & right_sources:
        raise ManifestError(f"{label} source IDs overlap.")
    left_hashes = {row["sha256"].lower() for row in left["sample_sha256"]}
    right_hashes = {row["sha256"].lower() for row in right["sample_sha256"]}
    if left_hashes & right_hashes:
        raise ManifestError(f"{label} files overlap by SHA-256.")


def _new_classifier(model_path: Path | None = None) -> Any:
    from ai_engine.models.deepfake_classifier import DeepfakeClassifier

    classifier = DeepfakeClassifier(model_path=model_path)
    if classifier.model is None or classifier.model_status != "READY":
        raise RuntimeError("The configured image checkpoint could not be loaded; calibration was not performed.")
    return classifier


def fit_image_temperature(
    *,
    training_manifest_path: Path,
    manifest_path: Path,
    dataset_root: Path,
    model_path: Path | None = None,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Fit using a reviewed train split for leakage checks and dedicated calibration data."""
    classifier = _new_classifier(model_path)
    training = load_dataset_manifest(training_manifest_path, dataset_root, class_names=classifier.class_names)
    dataset = load_dataset_manifest(manifest_path, dataset_root, class_names=classifier.class_names)
    _assert_disjoint_splits(training, dataset, "Training and calibration")
    sufficiency_issue = data_sufficiency_issue(_data_summary(dataset), split_name="Calibration")
    if sufficiency_issue:
        raise ManifestError(sufficiency_issue)
    logits, labels = _collect_logits(classifier, dataset)
    temperature = fit_temperature(logits, labels)
    raw_metrics = compute_classification_metrics(logits, labels, temperature=1.0, fake_index=classifier.class_names.index("fake"))
    scaled_metrics = compute_classification_metrics(logits, labels, temperature=temperature, fake_index=classifier.class_names.index("fake"))
    artifact = {
        "schema_version": ARTIFACT_SCHEMA_VERSION,
        "status": "INSUFFICIENT_DATA",
        "artifact_id": uuid.uuid4().hex,
        "method": METHOD,
        "model_identifier": MODEL_IDENTIFIER,
        "model_name": classifier.model_name,
        "model_version": classifier.model_version,
        "checkpoint_sha256": classifier.checkpoint_sha256,
        "class_names": list(classifier.class_names),
        "positive_class": "fake",
        "preprocessing_version": classifier.preprocessing_version,
        "temperature": temperature,
        "training_data": _data_summary(training),
        "calibration_data": _data_summary(dataset),
        "calibration_metrics": {"raw": raw_metrics, "temperature_scaled": scaled_metrics},
        "evaluation": None,
        "fit_timestamp": utc_timestamp(),
        "software_versions": {
            "python": sys.version.split()[0],
            "pytorch": torch.__version__,
            "pillow": Image.__version__ if hasattr(Image, "__version__") else "NOT_REPORTED",
        },
        "reason": "Temperature parameters were fitted, but independent evaluation has not completed; calibrated probabilities are withheld.",
        "next_action": "Run the evaluation command with a separately rights-reviewed, source-disjoint evaluation manifest.",
    }
    target = output_path or classifier.calibration_path
    atomic_write_json(target, artifact)
    status = inspect_calibration_artifact(
        checkpoint_hash=classifier.checkpoint_sha256,
        class_names=classifier.class_names,
        preprocessing=classifier.preprocessing_version,
        model_identifier=MODEL_IDENTIFIER,
        model_version=classifier.model_version,
        artifact_path=target,
    )
    return {"status": status["status"], "temperature": temperature, "calibration_metrics": artifact["calibration_metrics"], "artifact": str(Path(target).resolve())}


def evaluate_image_temperature(
    *,
    training_manifest_path: Path,
    manifest_path: Path,
    dataset_root: Path,
    model_path: Path | None = None,
    artifact_path: Path | None = None,
) -> dict[str, Any]:
    """Evaluate pending parameters after rechecking all three source-disjoint splits."""
    classifier = _new_classifier(model_path)
    target = artifact_path or classifier.calibration_path
    status = inspect_calibration_artifact(
        checkpoint_hash=classifier.checkpoint_sha256,
        class_names=classifier.class_names,
        preprocessing=classifier.preprocessing_version,
        model_identifier=MODEL_IDENTIFIER,
        model_version=classifier.model_version,
        artifact_path=target,
    )
    if status["status"] != "INSUFFICIENT_DATA" or not status["artifact_compatible"]:
        raise RuntimeError(f"No compatible fitted calibration artifact is available: {status['reason']}")
    target = Path(target).expanduser().resolve(strict=True)
    with target.open("rb") as source:
        raw_artifact = source.read(MAX_ARTIFACT_BYTES + 1)
    if len(raw_artifact) > MAX_ARTIFACT_BYTES:
        raise RuntimeError("Calibration artifact exceeds the safe size limit.")
    artifact = json.loads(raw_artifact.decode("utf-8"))
    if (
        not isinstance(artifact, dict)
        or not _verify_calibration_artifact_signature(artifact)
        or artifact.get("status") != "INSUFFICIENT_DATA"
        or artifact.get("artifact_id") != status.get("artifact_id")
    ):
        raise RuntimeError("The pending calibration artifact changed after compatibility validation; inspect it again before evaluation.")
    training_data = load_dataset_manifest(training_manifest_path, dataset_root, class_names=classifier.class_names)
    calibration_data = artifact["calibration_data"]
    evaluation_data = load_dataset_manifest(manifest_path, dataset_root, class_names=classifier.class_names)
    if training_data["manifest_sha256"] != artifact["training_data"].get("manifest_sha256"):
        raise ManifestError("The training manifest differs from the one recorded when this artifact was fitted.")
    _assert_disjoint_splits(training_data, calibration_data, "Training and calibration")
    _assert_disjoint_splits(training_data, evaluation_data, "Training and evaluation")
    _assert_disjoint_splits(calibration_data, evaluation_data, "Calibration and evaluation")

    sufficiency_issue = (
        data_sufficiency_issue(calibration_data, split_name="Calibration")
        or data_sufficiency_issue(_data_summary(evaluation_data), split_name="Evaluation")
    )
    if sufficiency_issue:
        artifact["status"] = "INSUFFICIENT_DATA"
        artifact["evaluation"] = None
        artifact["reason"] = sufficiency_issue
        artifact["next_action"] = "Collect a rights-reviewed, source-disjoint split meeting the per-class sample and source-group floors, then run evaluation again."
        atomic_write_json(target, artifact)
        return {
            "status": "INSUFFICIENT_DATA",
            "reason": sufficiency_issue,
            "next_action": artifact["next_action"],
            "temperature": None,
            "artifact": str(target),
        }

    logits, labels = _collect_logits(classifier, evaluation_data)
    temperature = float(artifact["temperature"])
    raw_metrics = compute_classification_metrics(logits, labels, temperature=1.0, fake_index=classifier.class_names.index("fake"))
    scaled_metrics = compute_classification_metrics(logits, labels, temperature=temperature, fake_index=classifier.class_names.index("fake"))
    if raw_metrics["roc_auc"] is None:
        raise ManifestError("Independent evaluation requires both classes so ROC-AUC can be measured.")
    nll_nonregression = scaled_metrics["nll"] <= raw_metrics["nll"] + 1e-9
    brier_nonregression = scaled_metrics["brier_score"] <= raw_metrics["brier_score"] + 1e-9
    validation_passed = nll_nonregression and brier_nonregression
    validation_reason = (
        "Temperature-scaled outputs passed the independent NLL and Brier non-regression checks. This does not establish forensic validity or model accuracy."
        if validation_passed
        else "Independent evaluation did not pass the predeclared NLL and Brier non-regression checks; calibrated probabilities remain withheld."
    )
    evaluation = {
        **_data_summary(evaluation_data),
        "independent": True,
        "artifact_id": artifact["artifact_id"],
        "evaluation_timestamp": utc_timestamp(),
        "metrics": {"raw": raw_metrics, "temperature_scaled": scaled_metrics},
        "validation_gate": {
            "passed": validation_passed,
            "criteria": [
                "temperature-scaled evaluation NLL must not exceed raw evaluation NLL by more than 1e-9",
                "temperature-scaled evaluation Brier score must not exceed raw evaluation Brier score by more than 1e-9",
            ],
            "nll_nonregression": nll_nonregression,
            "brier_nonregression": brier_nonregression,
            "ece_is_reported_diagnostically": True,
        },
    }
    artifact["status"] = "CALIBRATED" if validation_passed else "EVALUATION_FAILED"
    artifact["evaluation"] = evaluation
    artifact["reason"] = validation_reason
    artifact["next_action"] = (
        "Review all measured metrics and keep use within the documented data domain."
        if validation_passed
        else "Do not use the fitted temperature for inference. Review independent metrics and data-domain suitability before refitting."
    )
    atomic_write_json(target, artifact)
    return {
        "status": artifact["status"],
        "validation_gate": evaluation["validation_gate"],
        "temperature": temperature,
        "evaluation": evaluation,
        "artifact": str(target),
    }
