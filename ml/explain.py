from __future__ import annotations

import numpy as np

from ml.features.definitions import FEATURE_NAMES


def contributions(model, x: np.ndarray, background: np.ndarray) -> np.ndarray:
    """SHAP values per input feature, in log-odds of the uncalibrated model."""
    import shap

    if hasattr(model, "steps"):  # linear pipeline
        transform, linear = model[:-1], model[-1]
        values = shap.LinearExplainer(linear, transform.transform(background)).shap_values(transform.transform(x))
        names = transform.get_feature_names_out(FEATURE_NAMES)
        out = np.zeros((len(x), len(FEATURE_NAMES)))
        for column, name in enumerate(names):  # fold missing-value indicators into their feature
            out[:, FEATURE_NAMES.index(name.removeprefix("missingindicator_"))] += values[:, column]
        return out
    return np.asarray(shap.TreeExplainer(model).shap_values(x))
