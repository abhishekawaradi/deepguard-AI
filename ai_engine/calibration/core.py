"""Numerically stable temperature scaling and calibration artifact checks.

This module never fits from live uploads. Fitting and evaluation are performed
by the explicit local CLI against rights-reviewed, source-disjoint manifests.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import torch
import torch.nn.functional as functional
from sklearn.metrics import roc_auc_score
from dotenv import load_dotenv


CALIBRATION_STATUSES = frozenset({
    "NOT_CONFIGURED",
    "INVALID_ARTIFACT",
    "MODEL_MISMATCH",
    "INSUFFICIENT_DATA",
    "EVALUATION_FAILED",
    "CALIBRATED",
    "NOT_APPLICABLE",
})
ARTIFACT_SCHEMA_VERSION = 2
METHOD = "temperature_scaling"
MODEL_IDENTIFIER = "DeepGuard ResNet-18 image classifier"
PREPROCESSING_VERSION_PREFIX = "rgb-resize-{image_size}-imagenet-normalize-v1"
MIN_TEMPERATURE = 0.05
MAX_TEMPERATURE = 20.0
MAX_ARTIFACT_BYTES = 25_000_000
SIGNATURE_ALGORITHM = "HMAC-SHA256"
MIN_CALIBRATION_SAMPLES_PER_CLASS = 50
MIN_EVALUATION_SAMPLES_PER_CLASS = 50
MIN_CALIBRATION_SOURCE_GROUPS_PER_CLASS = 10
MIN_EVALUATION_SOURCE_GROUPS_PER_CLASS = 10
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env", override=False)


class CalibrationModelMismatch(ValueError):
    """A signed calibration artifact belongs to a different active model."""


def _signing_key() -> bytes | None:
    value = os.getenv("DEEPGUARD_CALIBRATION_SIGNING_KEY", "").strip()
    if not value or value.casefold().startswith("replace-with-"):
        return None
    encoded = value.encode("utf-8")
    return encoded if len(encoded) >= 32 else None


def _signature_for(payload: dict[str, Any], key: bytes) -> str:
    unsigned = {name: value for name, value in payload.items() if name != "integrity"}
    canonical = json.dumps(
        unsigned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hmac.new(key, canonical, hashlib.sha256).hexdigest()


def sign_calibration_artifact(payload: dict[str, Any]) -> dict[str, Any]:
    key = _signing_key()
    if key is None:
        raise ValueError(
            "Set DEEPGUARD_CALIBRATION_SIGNING_KEY to a private random value of at least 32 UTF-8 bytes before fitting or evaluating."
        )
    signed = dict(payload)
    signed.pop("integrity", None)
    signed["integrity"] = {
        "algorithm": SIGNATURE_ALGORITHM,
        "signature": _signature_for(signed, key),
    }
    return signed


def _verify_calibration_artifact_signature(payload: dict[str, Any]) -> bool:
    key = _signing_key()
    integrity = payload.get("integrity")
    if key is None or not isinstance(integrity, dict) or integrity.get("algorithm") != SIGNATURE_ALGORITHM:
        return False
    signature = integrity.get("signature")
    if not isinstance(signature, str) or len(signature) != 64:
        return False
    try:
        expected = _signature_for(payload, key)
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(signature, expected)


def preprocessing_version(image_size: int) -> str:
    return PREPROCESSING_VERSION_PREFIX.format(image_size=int(image_size))


def checkpoint_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def calibration_artifact_path() -> Path:
    configured = os.getenv("DEEPGUARD_IMAGE_CALIBRATION_PATH", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    project_root = Path(__file__).resolve().parents[2]
    return project_root / "output" / "calibration" / "image_temperature_v1.json"


def _as_logits_and_labels(
    logits: Any,
    labels: Any,
    *,
    class_count: int | None = None,
) -> tuple[torch.Tensor, torch.Tensor]:
    try:
        values = torch.as_tensor(logits, dtype=torch.float64, device="cpu")
        targets = torch.as_tensor(labels, dtype=torch.long, device="cpu").reshape(-1)
    except (TypeError, ValueError, RuntimeError) as exc:
        raise ValueError("Logits and labels must be numeric arrays.") from exc
    if values.ndim != 2 or values.shape[0] == 0 or values.shape[1] < 2:
        raise ValueError("Logits must be a non-empty N by C matrix with at least two classes.")
    if values.shape[0] != targets.numel():
        raise ValueError("Logit and label sample counts do not match.")
    if class_count is not None and values.shape[1] != class_count:
        raise ValueError("Logit class count does not match the model class mapping.")
    if not torch.isfinite(values).all():
        raise ValueError("Logits contain NaN or infinite values.")
    if torch.any(targets < 0) or torch.any(targets >= values.shape[1]):
        raise ValueError("Labels contain class indices outside the model class mapping.")
    return values, targets


def fit_temperature(logits: Any, labels: Any) -> float:
    """Fit one positive scalar temperature by minimizing calibration-set NLL."""
    values, targets = _as_logits_and_labels(logits, labels)
    if torch.unique(targets).numel() < 2:
        raise ValueError("Temperature fitting requires calibration samples from both classes.")

    log_temperature = torch.nn.Parameter(torch.zeros((), dtype=torch.float64))
    optimizer = torch.optim.LBFGS(
        [log_temperature],
        lr=0.25,
        max_iter=100,
        tolerance_grad=1e-10,
        tolerance_change=1e-12,
        line_search_fn="strong_wolfe",
    )
    lower = math.log(MIN_TEMPERATURE)
    upper = math.log(MAX_TEMPERATURE)

    def closure() -> torch.Tensor:
        optimizer.zero_grad()
        temperature = torch.exp(torch.clamp(log_temperature, min=lower, max=upper))
        loss = functional.cross_entropy(values / temperature, targets)
        if not torch.isfinite(loss):
            raise ValueError("Temperature fitting produced a non-finite objective.")
        loss.backward()
        return loss

    optimizer.step(closure)
    fitted = float(torch.exp(torch.clamp(log_temperature.detach(), min=lower, max=upper)).item())
    if not math.isfinite(fitted) or not MIN_TEMPERATURE <= fitted <= MAX_TEMPERATURE:
        raise ValueError("Fitted temperature is outside the supported safe range.")
    return fitted


def temperature_scaled_probabilities(logits: Any, temperature: float) -> np.ndarray:
    values, _ = _as_logits_and_labels(logits, [0] * len(logits))
    if isinstance(temperature, bool) or not isinstance(temperature, (int, float)):
        raise ValueError("Temperature must be a finite positive number.")
    temperature = float(temperature)
    if not math.isfinite(temperature) or not MIN_TEMPERATURE <= temperature <= MAX_TEMPERATURE:
        raise ValueError("Temperature must be finite and within the supported range.")
    probabilities = torch.softmax(values / temperature, dim=1).numpy()
    if not np.isfinite(probabilities).all():
        raise ValueError("Temperature scaling produced invalid probabilities.")
    return probabilities


def compute_classification_metrics(
    logits: Any,
    labels: Any,
    *,
    temperature: float = 1.0,
    fake_index: int = 0,
    bin_count: int = 10,
) -> dict[str, Any]:
    """Measure binary output calibration with equal-width positive-class bins.

    Brier score is mean squared error for the positive (fake) class probability.
    ECE is the sample-weighted absolute difference between mean fake probability
    and observed fake frequency in equal-width bins over [0, 1].
    """
    values, targets = _as_logits_and_labels(logits, labels)
    if values.shape[1] != 2:
        raise ValueError("Calibration metrics currently support the binary fake/real model only.")
    if not 0 <= fake_index < values.shape[1]:
        raise ValueError("Positive-class index is outside the model class mapping.")
    if isinstance(bin_count, bool) or not isinstance(bin_count, int) or bin_count < 2 or bin_count > 100:
        raise ValueError("ECE bin count must be an integer between 2 and 100.")
    probabilities = temperature_scaled_probabilities(values, temperature)
    fake_probabilities = probabilities[:, fake_index]
    fake_targets = (targets.numpy() == fake_index).astype(np.float64)
    predictions = probabilities.argmax(axis=1)
    class_count = probabilities.shape[1]
    predicted_fake = predictions == fake_index
    actual_fake = fake_targets.astype(bool)
    true_positive = int(np.count_nonzero(predicted_fake & actual_fake))
    false_positive = int(np.count_nonzero(predicted_fake & ~actual_fake))
    false_negative = int(np.count_nonzero(~predicted_fake & actual_fake))
    true_negative = int(np.count_nonzero(~predicted_fake & ~actual_fake))
    precision_fake = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0
    recall_fake = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0
    f1_fake = (
        2 * precision_fake * recall_fake / (precision_fake + recall_fake)
        if precision_fake + recall_fake
        else 0.0
    )

    nll = float(functional.cross_entropy(
        values / float(temperature), targets
    ).item())
    brier = float(np.mean(np.square(fake_probabilities - fake_targets)))
    accuracy = float(np.mean(predictions == targets.numpy()))
    roc_auc = None
    if np.unique(fake_targets).size == 2:
        roc_auc = float(roc_auc_score(fake_targets, fake_probabilities))

    edges = np.linspace(0.0, 1.0, bin_count + 1)
    reliability: list[dict[str, Any]] = []
    ece = 0.0
    for index in range(bin_count):
        lower, upper = float(edges[index]), float(edges[index + 1])
        included = (fake_probabilities >= lower) & (
            (fake_probabilities <= upper) if index == bin_count - 1 else (fake_probabilities < upper)
        )
        count = int(included.sum())
        mean_probability = float(fake_probabilities[included].mean()) if count else None
        observed_rate = float(fake_targets[included].mean()) if count else None
        if count:
            ece += count / len(fake_targets) * abs(mean_probability - observed_rate)
        reliability.append({
            "bin_lower": lower,
            "bin_upper": upper,
            "count": count,
            "mean_fake_probability": mean_probability,
            "observed_fake_rate": observed_rate,
        })

    return {
        "sample_count": int(len(fake_targets)),
        "class_distribution": {
            "fake": int(fake_targets.sum()),
            "real": int(len(fake_targets) - fake_targets.sum()),
        },
        "nll": nll,
        "brier_score": brier,
        "ece": float(ece),
        "ece_definition": "positive-class (fake) equal-width, sample-weighted absolute calibration error",
        "ece_bin_count": bin_count,
        "reliability_diagram": reliability,
        "accuracy": accuracy,
        "precision_fake": float(precision_fake),
        "recall_fake": float(recall_fake),
        "f1_fake": float(f1_fake),
        "confusion_matrix": [[true_negative, false_positive], [false_negative, true_positive]],
        "confusion_matrix_labels": ["real", "fake"],
        "roc_auc": roc_auc,
        "roc_auc_positive_class": "fake",
        "probability_class_count": class_count,
    }


def inspect_calibration_artifact(
    *,
    checkpoint_hash: str | None,
    class_names: Sequence[str],
    preprocessing: str,
    model_identifier: str = MODEL_IDENTIFIER,
    model_version: str = "NOT_REPORTED",
    artifact_path: Path | None = None,
) -> dict[str, Any]:
    """Read a JSON calibration artifact and report verified compatibility.

    Pickled model or calibration artifacts are never loaded. Only a signed,
    model-compatible artifact with verified independent evaluation is eligible
    to alter inference outputs.
    """
    path = Path(artifact_path) if artifact_path is not None else calibration_artifact_path()
    base: dict[str, Any] = {
        "status": "NOT_CONFIGURED",
        "method": METHOD,
        "model_identifier": model_identifier,
        "model_version": model_version or "NOT_REPORTED",
        "checkpoint_sha256": checkpoint_hash,
        "preprocessing_version": preprocessing,
        "artifact_compatible": False,
        "evaluation_complete": False,
        "temperature": None,
        "artifact_id": None,
        "artifact_schema_version": None,
        "integrity_verified": False,
        "class_names": list(class_names),
        "training_sample_count": None,
        "calibration_sample_count": None,
        "evaluation_sample_count": None,
        "training_data": None,
        "calibration_data": None,
        "evaluation_data": None,
        "fit_metrics": None,
        "metrics": None,
        "reason": "No image calibration artifact is configured for the active checkpoint.",
        "next_action": "Prepare rights-reviewed, source-disjoint training, calibration, and evaluation manifests, then run the calibration CLI.",
    }
    if not path.exists():
        return base
    try:
        if not path.is_file():
            raise ValueError("Calibration artifact is not a regular file or exceeds the size limit.")
        with path.open("rb") as source:
            raw_payload = source.read(MAX_ARTIFACT_BYTES + 1)
        if len(raw_payload) > MAX_ARTIFACT_BYTES:
            raise ValueError("Calibration artifact is not a regular file or exceeds the size limit.")
        payload = json.loads(raw_payload.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Calibration artifact must contain a JSON object.")
        if not _verify_calibration_artifact_signature(payload):
            raise ValueError("Calibration artifact integrity signature is missing, invalid, or cannot be verified with the configured private key.")
        if payload.get("schema_version") != ARTIFACT_SCHEMA_VERSION:
            raise ValueError("Unsupported calibration artifact schema version.")
        if payload.get("method") != METHOD:
            raise ValueError("Calibration method does not match the supported method.")
        if payload.get("model_identifier") != model_identifier:
            raise CalibrationModelMismatch("Calibration artifact targets a different model identifier.")
        if (payload.get("model_version") or "NOT_REPORTED") != (model_version or "NOT_REPORTED"):
            raise CalibrationModelMismatch("Calibration artifact model version does not match the active model.")
        if payload.get("checkpoint_sha256") != checkpoint_hash or not checkpoint_hash:
            raise CalibrationModelMismatch("Calibration artifact checkpoint SHA-256 does not match the active model.")
        if payload.get("class_names") != list(class_names):
            raise CalibrationModelMismatch("Calibration artifact class mapping does not match the active model.")
        if payload.get("positive_class") != "fake":
            raise ValueError("Calibration artifact positive-class definition is invalid.")
        if payload.get("preprocessing_version") != preprocessing:
            raise CalibrationModelMismatch("Calibration artifact preprocessing does not match the active model.")
        artifact_id = payload.get("artifact_id")
        if not isinstance(artifact_id, str) or len(artifact_id) != 32 or any(character not in "0123456789abcdef" for character in artifact_id):
            raise ValueError("Calibration artifact version identifier is invalid.")
        temperature = payload.get("temperature")
        if isinstance(temperature, bool) or not isinstance(temperature, (int, float)):
            raise ValueError("Calibration artifact temperature is missing or invalid.")
        temperature = float(temperature)
        if not math.isfinite(temperature) or not MIN_TEMPERATURE <= temperature <= MAX_TEMPERATURE:
            raise ValueError("Calibration artifact temperature is outside the supported range.")
        calibration_data = payload.get("calibration_data")
        if not isinstance(calibration_data, dict) or not _valid_data_summary(calibration_data):
            raise ValueError("Calibration dataset metadata is incomplete.")
        training_data = payload.get("training_data")
        if not isinstance(training_data, dict) or not _valid_data_summary(training_data):
            raise ValueError("Training dataset metadata is incomplete.")
        _ensure_disjoint_summaries(training_data, calibration_data, "Training and calibration")

        status = payload.get("status")
        if status not in {"INSUFFICIENT_DATA", "CALIBRATED", "EVALUATION_FAILED"}:
            raise ValueError("Calibration artifact status is invalid.")
        fit_metrics = payload.get("calibration_metrics")
        if not _valid_metric_pair(fit_metrics):
            raise ValueError("Calibration artifact fitting metrics are incomplete or invalid.")
        if any(
            block.get("sample_count") != calibration_data["sample_count"]
            for block in fit_metrics.values()
        ):
            raise ValueError("Calibration-fit metric sample counts do not match the calibration split.")
        base.update({
            "status": status,
            "artifact_compatible": True,
            "integrity_verified": True,
            "artifact_id": artifact_id,
            "temperature": temperature,
            "training_sample_count": training_data["sample_count"],
            "calibration_sample_count": calibration_data["sample_count"],
            "training_data": _public_data_summary(training_data),
            "calibration_data": _public_data_summary(calibration_data),
            "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
            "fit_metrics": fit_metrics,
            "reason": payload.get("reason") or "Calibration artifact is compatible with the active image model.",
            "next_action": payload.get("next_action") or "Review calibration and independent evaluation metrics before interpreting any output.",
        })
        evaluation = payload.get("evaluation")
        if status in {"CALIBRATED", "EVALUATION_FAILED"}:
            if not isinstance(evaluation, dict) or evaluation.get("independent") is not True or not _valid_data_summary(evaluation):
                raise ValueError("An evaluated calibration artifact must include an independent evaluation split.")
            if evaluation.get("artifact_id") != artifact_id:
                raise ValueError("Independent evaluation is not associated with this calibration artifact version.")
            _ensure_disjoint_summaries(training_data, evaluation, "Training and evaluation")
            _ensure_disjoint_summaries(calibration_data, evaluation, "Calibration and evaluation")
            metrics = evaluation.get("metrics")
            if not _valid_metric_pair(metrics):
                raise ValueError("Calibration artifact evaluation metrics are incomplete or invalid.")
            if any(block.get("sample_count") != evaluation["sample_count"] for block in metrics.values()):
                raise ValueError("Evaluation metric sample counts do not match the independent split.")
            gate = evaluation.get("validation_gate")
            if not isinstance(gate, dict):
                raise ValueError("Calibration artifact is missing its recorded independent metric gate.")
            nll_nonregression = metrics["temperature_scaled"]["nll"] <= metrics["raw"]["nll"] + 1e-9
            brier_nonregression = metrics["temperature_scaled"]["brier_score"] <= metrics["raw"]["brier_score"] + 1e-9
            gate_passed = nll_nonregression and brier_nonregression
            if (
                gate.get("nll_nonregression") is not nll_nonregression
                or gate.get("brier_nonregression") is not brier_nonregression
                or gate.get("passed") is not gate_passed
                or (status == "CALIBRATED") != gate_passed
            ):
                raise ValueError("Calibration status does not agree with the independent NLL/Brier gate.")
            base.update({
                "evaluation_complete": True,
                "evaluation_sample_count": evaluation["sample_count"],
                "evaluation_data": _public_data_summary(evaluation),
                "metrics": metrics,
            })
            if status == "CALIBRATED":
                base.update({
                    "reason": "Temperature-scaled outputs passed the recorded independent NLL and Brier non-regression checks. This does not establish forensic validity or model accuracy.",
                    "next_action": "Review all measured metrics and keep use within the documented data domain.",
                })
            sufficiency_issue = (
                data_sufficiency_issue(calibration_data, split_name="Calibration")
                or data_sufficiency_issue(evaluation, split_name="Evaluation")
            )
            if sufficiency_issue:
                base.update({
                    "status": "INSUFFICIENT_DATA",
                    "artifact_compatible": False,
                    "evaluation_complete": False,
                    "temperature": None,
                    "reason": sufficiency_issue,
                    "next_action": "Collect rights-reviewed, source-disjoint data meeting the per-class sample and source-group floors, then refit and reevaluate.",
                })
        elif status == "INSUFFICIENT_DATA":
            sufficiency_issue = data_sufficiency_issue(calibration_data, split_name="Calibration")
            if sufficiency_issue:
                base.update({
                    "artifact_compatible": False,
                    "temperature": None,
                    "reason": sufficiency_issue,
                    "next_action": "Collect a rights-reviewed calibration split meeting the per-class sample and source-group floors, then refit.",
                })
            else:
                base.update({
                    "reason": payload.get("reason") or "Temperature parameters were fitted, but independent evaluation has not completed; calibrated probabilities are withheld.",
                    "next_action": payload.get("next_action") or "Run the evaluation command with a separately rights-reviewed, source-disjoint evaluation manifest.",
                })
        return base
    except OSError:
        base.update({
            "status": "INVALID_ARTIFACT",
            "artifact_compatible": False,
            "reason": "The configured calibration artifact could not be read safely.",
            "next_action": "Check that the configured JSON artifact is readable and recreate it from the current checkpoint if necessary.",
        })
        return base
    except UnicodeError:
        base.update({
            "status": "INVALID_ARTIFACT",
            "artifact_compatible": False,
            "reason": "The calibration artifact is not valid UTF-8 JSON.",
            "next_action": "Recreate the artifact with the calibration CLI.",
        })
        return base
    except json.JSONDecodeError:
        base.update({
            "status": "INVALID_ARTIFACT",
            "artifact_compatible": False,
            "reason": "The calibration artifact contains invalid JSON.",
            "next_action": "Recreate the artifact with the calibration CLI.",
        })
        return base
    except CalibrationModelMismatch as exc:
        base.update({
            "status": "MODEL_MISMATCH",
            "artifact_compatible": False,
            "reason": str(exc)[:240],
            "next_action": "Fit and independently evaluate a new artifact for the active checkpoint, class mapping, and preprocessing configuration.",
        })
        return base
    except (TypeError, ValueError) as exc:
        base.update({
            "status": "INVALID_ARTIFACT",
            "artifact_compatible": False,
            "reason": str(exc)[:240],
            "next_action": "Recreate the signed calibration artifact with the CLI using the current model and verified training, calibration, and evaluation manifests.",
        })
        return base


def _valid_data_summary(value: dict[str, Any]) -> bool:
    count = value.get("sample_count")
    distribution = value.get("class_distribution")
    sample_rows = value.get("sample_sha256")
    if (
        not isinstance(value.get("dataset_id"), str)
        or not value["dataset_id"].strip()
        or not isinstance(value.get("split_id"), str)
        or not value["split_id"].strip()
        or not isinstance(count, int)
        or isinstance(count, bool)
        or count < 2
    ):
        return False
    if not isinstance(sample_rows, list) or len(sample_rows) != count:
        return False
    sample_hashes: set[str] = set()
    sample_sources: set[str] = set()
    sample_distribution = {"fake": 0, "real": 0}
    for row in sample_rows:
        if not isinstance(row, dict):
            return False
        digest = row.get("sha256")
        source_id = row.get("source_id")
        label = row.get("label")
        if (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(character not in "0123456789abcdef" for character in digest.lower())
            or not isinstance(source_id, str)
            or not source_id.strip()
            or label not in sample_distribution
            or digest in sample_hashes
        ):
            return False
        digest = digest.lower()
        if digest in sample_hashes:
            return False
        sample_hashes.add(digest)
        sample_sources.add(source_id)
        sample_distribution[label] += 1
    timestamp = value.get("rights_verified_at")
    try:
        if not isinstance(timestamp, str):
            return False
        datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError:
        return False
    return (
        isinstance(distribution, dict)
        and isinstance(distribution.get("fake"), int)
        and not isinstance(distribution.get("fake"), bool)
        and isinstance(distribution.get("real"), int)
        and not isinstance(distribution.get("real"), bool)
        and distribution["fake"] > 0
        and distribution["real"] > 0
        and distribution["fake"] + distribution["real"] == count
        and value.get("rights_status") == "VERIFIED"
        and isinstance(value.get("rights_reference"), str)
        and bool(value["rights_reference"].strip())
        and isinstance(value.get("rights_verified_by"), str)
        and bool(value["rights_verified_by"].strip())
        and isinstance(value.get("manifest_sha256"), str)
        and len(value["manifest_sha256"]) == 64
        and all(character in "0123456789abcdef" for character in value["manifest_sha256"].lower())
        and isinstance(value.get("source_ids"), list)
        and all(isinstance(source, str) and source.strip() for source in value["source_ids"])
        and len(value["source_ids"]) == len(set(value["source_ids"]))
        and set(value["source_ids"]) == sample_sources
        and sample_distribution == distribution
    )


def data_sufficiency_issue(
    summary: dict[str, Any],
    *,
    split_name: str,
    minimum_samples_per_class: int | None = None,
    minimum_source_groups_per_class: int | None = None,
) -> str | None:
    """Return why a split is too small for project calibration gates.

    These conservative operational floors do not establish representativeness,
    independence, or scientific validity; source IDs remain human supplied.
    """
    minimum_samples = minimum_samples_per_class or (
        MIN_CALIBRATION_SAMPLES_PER_CLASS
        if split_name.casefold().startswith("calibration")
        else MIN_EVALUATION_SAMPLES_PER_CLASS
    )
    minimum_groups = minimum_source_groups_per_class or (
        MIN_CALIBRATION_SOURCE_GROUPS_PER_CLASS
        if split_name.casefold().startswith("calibration")
        else MIN_EVALUATION_SOURCE_GROUPS_PER_CLASS
    )
    rows = summary.get("sample_sha256", [])
    sample_counts = {"fake": 0, "real": 0}
    source_groups: dict[str, set[str]] = {"fake": set(), "real": set()}
    for row in rows:
        if not isinstance(row, dict) or row.get("label") not in sample_counts:
            continue
        label = row["label"]
        sample_counts[label] += 1
        source_id = row.get("source_id")
        if isinstance(source_id, str) and source_id.strip():
            source_groups[label].add(source_id.strip().casefold())
    lacking_samples = any(sample_counts[label] < minimum_samples for label in sample_counts)
    lacking_groups = any(len(source_groups[label]) < minimum_groups for label in source_groups)
    if not lacking_samples and not lacking_groups:
        return None
    return (
        f"{split_name} split is below the project evidence floor: observed fake={sample_counts['fake']} "
        f"({len(source_groups['fake'])} source groups), real={sample_counts['real']} "
        f"({len(source_groups['real'])} source groups); require at least {minimum_samples} samples "
        f"and {minimum_groups} distinct source groups per class."
    )


def _source_keys(summary: dict[str, Any]) -> set[str]:
    return {source.strip().casefold() for source in summary.get("source_ids", []) if isinstance(source, str)}


def _sample_hashes(summary: dict[str, Any]) -> set[str]:
    return {row["sha256"].lower() for row in summary.get("sample_sha256", []) if isinstance(row, dict) and isinstance(row.get("sha256"), str)}


def _ensure_disjoint_summaries(left: dict[str, Any], right: dict[str, Any], label: str) -> None:
    if left.get("split_id") == right.get("split_id"):
        raise ValueError(f"{label} manifests must use different split IDs.")
    if _source_keys(left) & _source_keys(right):
        raise ValueError(f"{label} source IDs overlap.")
    if _sample_hashes(left) & _sample_hashes(right):
        raise ValueError(f"{label} samples overlap by SHA-256.")


def _public_data_summary(value: dict[str, Any]) -> dict[str, Any]:
    """Return review metadata without exposing per-sample hashes or source IDs."""
    fields = (
        "dataset_id", "split_id", "rights_status", "rights_reference",
        "rights_verified_at", "manifest_sha256", "sample_count", "class_distribution",
    )
    return {key: value.get(key) for key in fields}


def _finite_metric_block(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    sample_count = value.get("sample_count")
    if not isinstance(sample_count, int) or isinstance(sample_count, bool) or sample_count < 2:
        return False
    for key in ("nll", "brier_score", "ece", "accuracy", "precision_fake", "recall_fake", "f1_fake"):
        metric = value.get(key)
        if isinstance(metric, bool) or not isinstance(metric, (int, float)) or not math.isfinite(float(metric)):
            return False
    if value["nll"] < 0 or any(not 0 <= float(value[key]) <= 1 for key in ("brier_score", "ece", "accuracy", "precision_fake", "recall_fake", "f1_fake")):
        return False
    matrix = value.get("confusion_matrix")
    if (
        value.get("confusion_matrix_labels") != ["real", "fake"]
        or not isinstance(matrix, list)
        or len(matrix) != 2
        or any(not isinstance(row, list) or len(row) != 2 for row in matrix)
        or any(not isinstance(count, int) or isinstance(count, bool) or count < 0 for row in matrix for count in row)
        or sum(sum(row) for row in matrix) != sample_count
    ):
        return False
    true_negative, false_positive = matrix[0]
    false_negative, true_positive = matrix[1]
    expected_precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0
    expected_recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0
    expected_f1 = 2 * expected_precision * expected_recall / (expected_precision + expected_recall) if expected_precision + expected_recall else 0.0
    if (
        abs(float(value["accuracy"]) - (true_negative + true_positive) / sample_count) > 1e-9
        or abs(float(value["precision_fake"]) - expected_precision) > 1e-9
        or abs(float(value["recall_fake"]) - expected_recall) > 1e-9
        or abs(float(value["f1_fake"]) - expected_f1) > 1e-9
    ):
        return False
    roc_auc = value.get("roc_auc")
    if not (
        isinstance(roc_auc, (int, float))
        and not isinstance(roc_auc, bool)
        and math.isfinite(float(roc_auc))
        and 0 <= float(roc_auc) <= 1
    ):
        return False
    bins = value.get("reliability_diagram")
    bin_count = value.get("ece_bin_count")
    if not isinstance(bin_count, int) or not 2 <= bin_count <= 100 or not isinstance(bins, list) or len(bins) != bin_count:
        return False
    if any(not isinstance(row, dict) or not isinstance(row.get("count"), int) or row["count"] < 0 for row in bins):
        return False
    if sum(row["count"] for row in bins) != sample_count:
        return False
    for row in bins:
        mean_probability = row.get("mean_fake_probability")
        observed_rate = row.get("observed_fake_rate")
        if row["count"] == 0:
            if mean_probability is not None or observed_rate is not None:
                return False
        elif any(
            isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(float(number)) or not 0 <= float(number) <= 1
            for number in (mean_probability, observed_rate)
        ):
            return False
    return True


def _valid_metric_pair(value: Any) -> bool:
    return isinstance(value, dict) and _finite_metric_block(value.get("raw")) and _finite_metric_block(value.get("temperature_scaled"))


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Sign and atomically write a calibration artifact without unsafe deserialization."""
    path = Path(path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    signed_payload = sign_calibration_artifact(payload)
    serialized = json.dumps(signed_payload, indent=2, sort_keys=True, allow_nan=False) + "\n"
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as temporary:
            temporary.write(serialized)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
