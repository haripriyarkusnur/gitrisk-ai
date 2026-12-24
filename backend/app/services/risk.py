from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.logging import log
from backend.app.models import Analysis, Deployment, now
from backend.app.services.coverage import coverage_of
from code_intelligence.changes import ChangeSet
from code_intelligence.impact_analysis import ImpactResult
from code_intelligence.model import component_of
from ml import heuristic
from ml.features.definitions import FEATURE_NAMES, OBSERVATION_DAYS, criticality
from ml.registry import current_model

MIN_DEPLOYMENTS = 5
WINDOW = timedelta(days=OBSERVATION_DAYS)


def is_regression(d: Deployment) -> bool:
    return d.regressed_at is not None and d.deployed_at <= d.regressed_at <= d.deployed_at + WINDOW


def failure_rate(db: Session, repository, components: set[str]) -> float | None:
    """Share of past deployments touching these components that regressed, once their window has closed."""
    rows = db.scalars(select(Deployment).where(
        Deployment.repository_id == repository.id, Deployment.deployed_at < now() - WINDOW,
        Deployment.is_synthetic == repository.is_demo,
    ).order_by(Deployment.deployed_at.desc()).limit(500))
    outcomes = [is_regression(d) for d in rows if components & set(d.components)]
    return round(sum(outcomes) / len(outcomes), 4) if len(outcomes) >= MIN_DEPLOYMENTS else None


def assess_risk(
    db: Session, analysis: Analysis, changes: ChangeSet, impact: ImpactResult, change_frequency: int | None
) -> tuple[dict, list[str]]:
    repository = analysis.pull_request.repository
    code = [f for f in changes.files if f["analyzed"] and not f["is_test"]]
    changed = {component_of(f["path"]) for f in code}
    affected = sorted(changed) + [c["name"] for c in impact.components]
    critical, critical_component = criticality(affected, repository.critical_paths)
    measured = [f["path"] for f in code if f["status"] != "removed"]
    coverage, coverage_sha = coverage_of(db, repository, analysis.head_sha, analysis.base_sha, measured)
    features = {
        "files_changed": len(changes.files),
        "lines_changed": sum(f["additions"] + f["deletions"] for f in changes.files),
        "max_complexity": max((s.complexity for s in changes.symbols if s.change != "removed" and not s.is_test), default=0),
        "dependency_count": len(impact.components),
        "criticality": critical,
        "historical_failure_rate": failure_rate(db, repository, changed) if changed else None,
        "test_coverage": coverage,
        "change_frequency": change_frequency,
    }
    if set(features) != set(FEATURE_NAMES):
        raise RuntimeError("feature definitions and extraction disagree")
    baseline = heuristic.score(
        {**features, "broken_callers": len(impact.broken_callers), "untested_changes": len(impact.untested),
         "uncovered_share": None if coverage is None else 1 - coverage})
    for factor in baseline["factors"]:
        if factor["feature"] == "criticality":
            factor["value"] = critical_component
        elif factor["feature"] == "uncovered_share":
            factor["value"] = f"{coverage:.0%} covered"

    try:
        model = current_model().predict(features) if current_model() else None
    except Exception:  # the model is advisory; losing it must not lose the report
        log("model prediction failed", logging.ERROR, exc_info=True)
        model = None

    limitations = []
    if coverage is not None and coverage_sha != analysis.head_sha:
        limitations.append(f"Test coverage was measured at the base commit {coverage_sha[:12]}, before this change.")
    if get_settings().risk_scorer == "model" and model is not None:
        headline = {"kind": "model", "level": model["level"], "score": model["probability"], "version": model["version"],
                    "factors": [f for f in model["factors"] if f["contribution"] > 0]}
        if model["is_synthetic"]:
            limitations.append("The risk probability comes from a model trained on simulated outcomes, not real deployments.")
    else:
        headline = {"kind": "heuristic", **{k: baseline[k] for k in ("level", "score", "version", "factors")}}
        limitations.append("The risk score comes from fixed rules. It is not a probability of failure.")
    return {**headline, "features": features, "heuristic": baseline, "model": model}, limitations
