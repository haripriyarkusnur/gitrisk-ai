from __future__ import annotations

import numpy as np
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
)


def best_f1_threshold(y: np.ndarray, p: np.ndarray) -> float:
    precision, recall, thresholds = precision_recall_curve(y, p)
    f1 = 2 * precision * recall / np.maximum(precision + recall, 1e-12)
    return float(thresholds[int(np.argmax(f1[:-1]))])


def calibration(y: np.ndarray, p: np.ndarray, bins: int = 10) -> tuple[float, list[dict]]:
    """Expected calibration error over equal-count bins, and the bins themselves."""
    rows, error = [], 0.0
    for index in np.array_split(np.argsort(p, kind="stable"), bins):
        predicted, observed = float(p[index].mean()), float(y[index].mean())
        error += len(index) / len(y) * abs(predicted - observed)
        rows.append({"predicted": round(predicted, 4), "observed": round(observed, 4), "count": len(index)})
    return float(error), rows


def evaluate(y: np.ndarray, p: np.ndarray, threshold: float, probabilistic: bool = True, seed: int = 0) -> dict:
    predicted = p >= threshold
    rng = np.random.default_rng(seed)
    samples = []
    for _ in range(300):
        index = rng.integers(0, len(y), len(y))
        if y[index].any():
            samples.append(average_precision_score(y[index], p[index]))
    out = {
        "pr_auc": average_precision_score(y, p),
        "pr_auc_low": np.percentile(samples, 2.5),
        "pr_auc_high": np.percentile(samples, 97.5),
        "roc_auc": roc_auc_score(y, p),
        "precision": precision_score(y, predicted, zero_division=0),
        "recall": recall_score(y, predicted),
        "f1": f1_score(y, predicted),
        "threshold": threshold,
    }
    out = {k: round(float(v), 4) for k, v in out.items()}
    if probabilistic:
        error, rows = calibration(y, p)
        out |= {"brier": round(float(brier_score_loss(y, p)), 4), "ece": round(error, 4), "reliability": rows}
    return out
