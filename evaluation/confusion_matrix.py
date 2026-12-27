from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
from sklearn.metrics import confusion_matrix


def calculate_confusion_matrix(
    y_true: List[int],
    y_pred: List[int],
) -> Dict[str, Any]:
    """
    Generate a binary confusion matrix.

    Matrix layout:

                    Predicted
                 REAL    FAKE
    Actual REAL   TN      FP
    Actual FAKE   FN      TP
    """

    y_true_array = np.asarray(
        y_true,
        dtype=int,
    )

    y_pred_array = np.asarray(
        y_pred,
        dtype=int,
    )

    matrix = confusion_matrix(
        y_true_array,
        y_pred_array,
        labels=[0, 1],
    )

    tn, fp, fn, tp = matrix.ravel()

    return {
        "matrix": matrix.tolist(),
        "labels": [
            "REAL",
            "FAKE",
        ],
        "true_negative": int(tn),
        "false_positive": int(fp),
        "false_negative": int(fn),
        "true_positive": int(tp),
        "class_mapping": {
            "0": "REAL",
            "1": "FAKE",
        },
    }
