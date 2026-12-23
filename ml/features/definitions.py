"""The single definition of model features, used by both training and serving.

Changing a feature's meaning requires a new FEATURE_VERSION; the registry refuses a model
trained on a different version.
"""

from __future__ import annotations

import fnmatch
import math

FEATURE_VERSION = "features-v1"
TARGET = "regression_within_7d"
TARGET_DEFINITION = (
    "1 when a deployment containing the change is linked to a production incident or rollback that started "
    "within 7 days after that deployment, otherwise 0. Only deployments older than 7 days are labelled. "
    "Reverted commits and failed CI runs are not failures by themselves."
)
OBSERVATION_DAYS = 7

FEATURES = {
    "files_changed": "Files changed",
    "lines_changed": "Lines added and deleted",
    "max_complexity": "Highest complexity among changed functions",
    "dependency_count": "Components that depend on the change",
    "criticality": "Criticality of the affected components (0-1)",
    "historical_failure_rate": "Past failure rate of deployments touching these components",
    "test_coverage": "Coverage of the changed files (0-1)",
    "change_frequency": "Commits to the changed files in the last 90 days",
}
FEATURE_NAMES = list(FEATURES)

# Used only when an organization has not configured its own critical paths.
DEFAULT_CRITICAL = {
    "payment": 1.0, "billing": 0.9, "checkout": 0.9, "auth": 0.9, "security": 0.9, "migration": 0.8, "order": 0.7,
    "database": 0.7, "db": 0.7, "session": 0.6, "api": 0.5,
}


def criticality(components: list[str], critical_paths: dict[str, float] | None) -> tuple[float, str | None]:
    """Highest criticality among components, and the component responsible for it."""
    best, owner = 0.0, None
    for component in components:
        if critical_paths:
            value = max((w for glob, w in critical_paths.items() if fnmatch.fnmatch(component, glob)), default=0.0)
        else:
            words = component.lower().replace("/", "_").replace("-", "_").split("_")
            value = max(
                (w for key, w in DEFAULT_CRITICAL.items() if any(x in {key, key + "s"} for x in words)), default=0.0
            )
        if value > best:
            best, owner = value, component
    return best, owner


def as_row(features: dict) -> list[float]:
    return [math.nan if features.get(name) is None else float(features[name]) for name in FEATURE_NAMES]
