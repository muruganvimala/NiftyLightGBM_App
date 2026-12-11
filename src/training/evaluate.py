"""Chronological model evaluation helpers."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    log_loss,
)

from src.labeling.target_generator import CLASS_ORDER


def evaluate_predictions(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    labels: list[str] | tuple[str, ...] = CLASS_ORDER,
) -> dict[str, Any]:
    present = [label for label in labels if label in set(y_true) | set(y_pred)]
    y_true_array = np.asarray(y_true)
    y_pred_array = np.asarray(y_pred)
    return {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "balanced_accuracy": float(
            balanced_accuracy_score(y_true_array, y_pred_array)
        ),
        "macro_f1": float(f1_score(y_true, y_pred, labels=present, average="macro", zero_division=0)),
        "weighted_f1": float(
            f1_score(y_true, y_pred, labels=present, average="weighted", zero_division=0)
        ),
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=present).tolist(),
        "class_labels": present,
        "classification_report": classification_report(
            y_true, y_pred, labels=present, zero_division=0, output_dict=True
        ),
    }


def evaluate_numeric_predictions(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    probabilities: np.ndarray,
) -> dict[str, Any]:
    """Return full multiclass metrics using numeric class IDs."""
    report = classification_report(
        y_true,
        y_pred,
        labels=[0, 1, 2],
        target_names=["DOWN", "SIDEWAYS", "UP"],
        zero_division=0,
        output_dict=True,
    )
    per_class = {
        name: {
            "precision": float(report[name]["precision"]),
            "recall": float(report[name]["recall"]),
            "f1": float(report[name]["f1-score"]),
            "support": int(report[name]["support"]),
        }
        for name in ("DOWN", "SIDEWAYS", "UP")
    }
    return {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "balanced_accuracy": float(balanced_accuracy_score(y_true, y_pred)),
        "precision_recall_f1_by_class": per_class,
        "macro_f1": float(f1_score(y_true, y_pred, average="macro", zero_division=0)),
        "weighted_f1": float(f1_score(y_true, y_pred, average="weighted", zero_division=0)),
        "multiclass_log_loss": float(
            log_loss(y_true, probabilities, labels=[0, 1, 2])
        ),
        "confusion_matrix": confusion_matrix(
            y_true, y_pred, labels=[0, 1, 2]
        ).tolist(),
        "class_labels": [0, 1, 2],
    }
