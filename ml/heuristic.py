"""Transparent rule-based baseline. A score, not a probability: it has not been fitted to outcomes."""

from __future__ import annotations

VERSION = "heuristic-v2"
LEVELS = {"medium": 0.35, "high": 0.60}

# signal: (weight, value at which the signal is fully on, label)
RULES = {
    "criticality": (0.35, 1.0, "Critical component affected"),
    "dependency_count": (0.35, 6, "Downstream components depend on the change"),
    "historical_failure_rate": (0.40, 0.5, "Past deployments touching these components failed"),
    "broken_callers": (0.70, 1, "Removed code still has callers"),
    "lines_changed": (0.30, 500, "Large change"),
    "files_changed": (0.15, 20, "Many files changed"),
    "max_complexity": (0.25, 20, "Complex functions changed"),
    "untested_changes": (0.20, 3, "Changed code that no test was found to reach"),
    "uncovered_share": (0.30, 1.0, "Changed files have untested lines"),
    "change_frequency": (0.10, 30, "Frequently modified files"),
}


def score(signals: dict) -> dict:
    """Combine signals as 1 - prod(1 - weight * strength), so each one can only raise the score."""
    remaining, factors = 1.0, []
    for name, (weight, saturation, label) in RULES.items():
        value = signals.get(name)
        if not value:
            continue
        part = weight * min(float(value) / saturation, 1.0)
        remaining *= 1 - part
        factors.append({"feature": name, "label": label, "value": value, "contribution": round(part, 3)})
    total = round(1 - remaining, 3)
    return {
        "score": total,
        "level": level(total, LEVELS),
        "factors": sorted(factors, key=lambda f: -f["contribution"]),
        "version": VERSION,
    }


def level(value: float, thresholds: dict[str, float]) -> str:
    return "HIGH" if value >= thresholds["high"] else "MEDIUM" if value >= thresholds["medium"] else "LOW"
