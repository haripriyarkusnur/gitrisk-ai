"""Load registered models and score with them."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np

from ml.explain import contributions
from ml.features.definitions import FEATURE_NAMES, FEATURE_VERSION, FEATURES, as_row
from ml.heuristic import level

REGISTRY = Path(__file__).parent / "models"


class RiskModel:
    def __init__(self, folder: Path):
        self.metadata = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
        if self.metadata["feature_version"] != FEATURE_VERSION:
            raise ValueError(f"{folder.name} needs {self.metadata['feature_version']}, code provides {FEATURE_VERSION}")
        self._bundle = joblib.load(folder / "model.joblib")

    def predict(self, features: dict) -> dict:
        x = np.array([as_row(features)])
        probability = float(self._bundle["calibrated"].predict_proba(x)[0, 1])
        values = contributions(self._bundle["model"], x, self._bundle["background"])[0]
        factors = [
            {"feature": n, "label": FEATURES[n], "value": features.get(n), "contribution": round(float(v), 3)}
            for n, v in zip(FEATURE_NAMES, values, strict=True)
        ]
        return {
            "probability": round(probability, 4),
            "level": level(probability, self.metadata["levels"]),
            "factors": sorted(factors, key=lambda f: -abs(f["contribution"])),
            "version": self.metadata["version"],
            "data_source": self.metadata["data_source"],
            "is_synthetic": self.metadata["is_synthetic"],
        }


@lru_cache
def current_model() -> RiskModel | None:
    pointer = REGISTRY / "CURRENT"
    return RiskModel(REGISTRY / pointer.read_text(encoding="utf-8").strip()) if pointer.exists() else None


def serving_model() -> RiskModel | None:
    """The model the application may use: only one trained on real outcomes. A simulated one is for testing the pipeline."""
    model = current_model()
    return model if model and not model.metadata["is_synthetic"] else None


def all_metadata() -> list[dict]:
    items = [json.loads(p.read_text(encoding="utf-8")) for p in REGISTRY.glob("*/metadata.json")]
    return sorted(items, key=lambda m: m["created_at"], reverse=True)

