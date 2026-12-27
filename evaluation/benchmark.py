from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List

from evaluation.confusion_matrix import (
    calculate_confusion_matrix,
)
from evaluation.metrics import calculate_metrics
from evaluation.roc_curve import calculate_roc


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = Path(os.environ.get(
    "DEEPGUARD_EVALUATION_OUTPUT_DIR",
    PROJECT_ROOT / "evaluation" / "results",
)).expanduser().resolve()

RESULTS_DIR.mkdir(
    parents=True,
    exist_ok=True,
)


def evaluate_predictions(
    *,
    model_name: str,
    y_true: List[int],
    y_pred: List[int],
    y_probability: List[float] | None = None,
    dataset: str = "unknown",
    sample_count: int | None = None,
) -> Dict[str, Any]:
    """
    Create a complete evaluation report for a binary classifier.
    """

    metrics = calculate_metrics(
        y_true=y_true,
        y_pred=y_pred,
        y_probability=y_probability,
    )

    matrix = calculate_confusion_matrix(
        y_true=y_true,
        y_pred=y_pred,
    )

    report: Dict[str, Any] = {
        "model": model_name,
        "dataset": dataset,
        "sample_count": (
            sample_count
            if sample_count is not None
            else len(y_true)
        ),
        "class_mapping": {
            "0": "REAL",
            "1": "FAKE",
        },
        "metrics": metrics,
        "confusion_matrix": matrix,
        "evaluation_type": "prototype_binary_classification",
        "calibrated": False,
        "limitations": [
            "Evaluation results describe the supplied prototype test set.",
            "Classifier probabilities are not calibrated forensic certainty.",
            "Performance may change on unseen datasets, attacks, "
            "speakers, codecs and recording conditions.",
        ],
    }

    if y_probability is not None:
        report["roc"] = calculate_roc(
            y_true=y_true,
            y_probability=y_probability,
        )
    else:
        report["roc"] = None

    return report


def save_json(
    data: Dict[str, Any],
    filename: str,
) -> Path:
    """
    Save an evaluation result as formatted JSON.
    """

    output_path = RESULTS_DIR / filename

    with output_path.open(
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            data,
            file,
            indent=2,
        )

    return output_path


def load_json(
    filename: str,
) -> Dict[str, Any]:
    """
    Load an evaluation result JSON.
    """

    input_path = RESULTS_DIR / filename

    with input_path.open(
        "r",
        encoding="utf-8",
    ) as file:
        return json.load(file)
