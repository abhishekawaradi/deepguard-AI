from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
from sklearn.metrics import (
    average_precision_score,
    accuracy_score,
    balanced_accuracy_score,
    confusion_matrix,
    log_loss,
    roc_auc_score,
)


def _wilson_interval(successes: int, trials: int, z: float = 1.96) -> dict[str, float | int] | None:
    """Return a two-sided 95% Wilson interval for a binomial proportion."""
    if trials <= 0:
        return None
    proportion = successes / trials
    z_squared = z * z
    denominator = 1 + z_squared / trials
    center = (proportion + z_squared / (2 * trials)) / denominator
    margin = z * np.sqrt(
        (proportion * (1 - proportion) / trials)
        + (z_squared / (4 * trials * trials))
    ) / denominator
    return {
        "successes": int(successes),
        "trials": int(trials),
        "lower_95": round(float(max(0.0, center - margin)), 6),
        "upper_95": round(float(min(1.0, center + margin)), 6),
        "method": "wilson_score",
    }


def _calibration_summary(y_true: np.ndarray, probability: np.ndarray, bins: int = 10) -> dict[str, Any]:
    """Summarize class-1 calibration without implying the model is calibrated."""
    boundaries = np.linspace(0.0, 1.0, bins + 1)
    reliability_bins = []
    weighted_error = 0.0
    for index in range(bins):
        lower = boundaries[index]
        upper = boundaries[index + 1]
        mask = (probability >= lower) & (
            probability <= upper if index == bins - 1 else probability < upper
        )
        count = int(mask.sum())
        if not count:
            continue
        mean_score = float(probability[mask].mean())
        observed_rate = float(y_true[mask].mean())
        weighted_error += (count / len(y_true)) * abs(mean_score - observed_rate)
        reliability_bins.append({
            "lower_bound": round(float(lower), 6),
            "upper_bound": round(float(upper), 6),
            "sample_count": count,
            "mean_fake_score": round(mean_score, 6),
            "observed_fake_rate": round(observed_rate, 6),
        })
    return {
        "expected_calibration_error": round(float(weighted_error), 6),
        "bin_count": bins,
        "bins": reliability_bins,
        "interpretation": "Descriptive test-set metric only; it does not certify calibration.",
    }


def calculate_metrics(
    y_true: List[int],
    y_pred: List[int],
    y_probability: List[float] | None = None,
) -> Dict[str, Any]:
    """
    Calculate binary classification metrics.

    Class convention used by DeepGuard evaluation:
        0 = REAL
        1 = FAKE
    """

    y_true_raw = np.asarray(y_true)
    y_pred_raw = np.asarray(y_pred)

    if y_true_raw.ndim != 1 or y_pred_raw.ndim != 1:
        raise ValueError("y_true and y_pred must be one-dimensional binary label lists.")
    if not np.isin(y_true_raw, [0, 1]).all() or not np.isin(y_pred_raw, [0, 1]).all():
        raise ValueError("Labels must use the documented binary mapping: 0=REAL, 1=FAKE.")
    y_true_array = y_true_raw.astype(int)
    y_pred_array = y_pred_raw.astype(int)

    if len(y_true_array) != len(y_pred_array):
        raise ValueError(
            "y_true and y_pred must have the same length."
        )

    if len(y_true_array) == 0:
        raise ValueError(
            "At least one evaluation sample is required."
        )

    accuracy = accuracy_score(y_true_array, y_pred_array)

    cm = confusion_matrix(
        y_true_array,
        y_pred_array,
        labels=[0, 1],
    )

    true_negative, false_positive, false_negative, true_positive = (int(value) for value in cm.ravel())
    true_count = true_negative + false_positive
    fake_count = false_negative + true_positive
    predicted_real_count = true_negative + false_negative
    predicted_fake_count = false_positive + true_positive
    precision_real = true_negative / predicted_real_count if predicted_real_count else 0.0
    recall_real = true_negative / true_count if true_count else 0.0
    precision_fake = true_positive / predicted_fake_count if predicted_fake_count else 0.0
    recall_fake = true_positive / fake_count if fake_count else 0.0
    f1_real = 2 * precision_real * recall_real / (precision_real + recall_real) if precision_real + recall_real else 0.0
    f1_fake = 2 * precision_fake * recall_fake / (precision_fake + recall_fake) if precision_fake + recall_fake else 0.0

    result: Dict[str, Any] = {
        "accuracy": round(float(accuracy), 6),
        "balanced_accuracy": round(float(balanced_accuracy_score(y_true_array, y_pred_array)), 6),
        "precision_fake": round(float(precision_fake), 6),
        "recall_fake": round(float(recall_fake), 6),
        "f1_fake": round(float(f1_fake), 6),
        "precision_real": round(float(precision_real), 6),
        "recall_real": round(float(recall_real), 6),
        "f1_real": round(float(f1_real), 6),
        "macro_f1": round(float((f1_real + f1_fake) / 2), 6),
        "specificity_real": round(float(recall_real), 6),
        "false_positive_rate": round(float(false_positive / true_count), 6) if true_count else None,
        "false_negative_rate": round(float(false_negative / fake_count), 6) if fake_count else None,
        "confusion_matrix": cm.tolist(),
        "class_counts": {"REAL": true_count, "FAKE": fake_count},
        "confidence_intervals_95": {
            "accuracy": _wilson_interval(true_negative + true_positive, len(y_true_array)),
            "precision_fake": _wilson_interval(true_positive, predicted_fake_count),
            "recall_fake": _wilson_interval(true_positive, fake_count),
            "specificity_real": _wilson_interval(true_negative, true_count),
        },
        "confidence_interval_note": "Wilson intervals treat samples as independent and do not account for source/speaker clustering.",
        "class_mapping": {
            "0": "REAL",
            "1": "FAKE",
        },
        "sample_count": int(len(y_true_array)),
    }

    if y_probability is not None:
        probability_array = np.asarray(y_probability, dtype=float)

        if probability_array.ndim != 1:
            raise ValueError("y_probability must be a one-dimensional list of class-1 scores.")

        if len(probability_array) != len(y_true_array):
            raise ValueError(
                "y_probability must have the same length as y_true."
            )

        if not np.all(np.isfinite(probability_array)) or np.any((probability_array < 0) | (probability_array > 1)):
            raise ValueError("y_probability values must be finite and between zero and one.")

        try:
            result["roc_auc"] = round(float(roc_auc_score(y_true_array, probability_array)), 6)
        except ValueError:
            result["roc_auc"] = None
        try:
            result["average_precision_fake"] = round(float(average_precision_score(y_true_array, probability_array)), 6)
        except ValueError:
            result["average_precision_fake"] = None
        result["brier_score_fake"] = round(float(np.mean(np.square(probability_array - y_true_array))), 6)
        result["log_loss"] = round(float(log_loss(y_true_array, probability_array, labels=[0, 1])), 6)
        result["calibration_summary_fake"] = _calibration_summary(y_true_array, probability_array)

    return result
