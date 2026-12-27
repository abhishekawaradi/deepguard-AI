from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
from sklearn.metrics import roc_auc_score, roc_curve


def calculate_roc(
    y_true: List[int],
    y_probability: List[float],
) -> Dict[str, Any]:
    """
    Calculate ROC curve points and ROC-AUC.

    y_probability must contain the probability of class 1,
    where class 1 = FAKE.
    """

    y_true_array = np.asarray(
        y_true,
        dtype=int,
    )

    probability_array = np.asarray(
        y_probability,
        dtype=float,
    )

    if len(y_true_array) != len(probability_array):
        raise ValueError(
            "y_true and y_probability must have the same length."
        )

    if len(y_true_array) == 0:
        raise ValueError(
            "At least one evaluation sample is required."
        )

    try:
        false_positive_rate, true_positive_rate, thresholds = (
            roc_curve(
                y_true_array,
                probability_array,
            )
        )

        auc = roc_auc_score(
            y_true_array,
            probability_array,
        )

        return {
            "roc_auc": round(float(auc), 6),
            "false_positive_rate": [
                round(float(value), 6)
                for value in false_positive_rate
            ],
            "true_positive_rate": [
                round(float(value), 6)
                for value in true_positive_rate
            ],
            "thresholds": [
                round(float(value), 6)
                if np.isfinite(value)
                else None
                for value in thresholds
            ],
            "class_mapping": {
                "0": "REAL",
                "1": "FAKE",
            },
        }

    except ValueError:
        return {
            "roc_auc": None,
            "false_positive_rate": [],
            "true_positive_rate": [],
            "thresholds": [],
            "class_mapping": {
                "0": "REAL",
                "1": "FAKE",
            },
            "message": (
                "ROC-AUC could not be calculated because "
                "both classes were not represented."
            ),
        }
