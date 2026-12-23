"""Feature drift: population stability index (PSI) of recent analyses against the training data."""

from __future__ import annotations

import numpy as np

ALERT = 0.2


def _fractions(values: np.ndarray, edges: list[float]) -> np.ndarray:
    counts = np.bincount(np.searchsorted(edges, values, side="right"), minlength=len(edges) + 1)
    return counts / len(values)


def reference_bins(values: np.ndarray) -> dict:
    values = values[~np.isnan(values)]
    # Tied values merge deciles, so store the fraction each bin really holds.
    edges = np.unique(np.quantile(values, np.linspace(0.1, 0.9, 9))).round(4).tolist()
    return {"edges": edges, "fractions": _fractions(values, edges).round(5).tolist()}


def drift(metadata: dict, rows: list[dict], minimum: int = 50) -> dict:
    result = {"status": "insufficient_data", "observations": len(rows), "required": minimum, "features": {}}
    if len(rows) < minimum:
        return result
    for name, reference in metadata["reference"].items():
        values = np.array([r[name] for r in rows if r.get(name) is not None], dtype=float)
        if len(values) < minimum:
            continue
        actual = np.clip(_fractions(values, reference["edges"]), 1e-3, None)
        expected = np.clip(reference["fractions"], 1e-3, None)
        result["features"][name] = round(float(np.sum((actual - expected) * np.log(actual / expected))), 3)
    result["status"] = "shifted" if any(v > ALERT for v in result["features"].values()) else "stable"
    return result
