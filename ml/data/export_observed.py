"""Export real deployment outcomes as a training file for one organization.

    python -m ml.data.export_observed --org 1 --output observed.csv
    python -m ml.training.train --data observed.csv

Features are the ones stored when the pull request was analyzed, never recomputed later, so nothing
learned after the deployment can leak into them. Simulated rows are excluded.
"""

from __future__ import annotations

import argparse
from datetime import timedelta
from pathlib import Path

import pandas as pd
from sqlalchemy import select

from backend.app.core.db import new_session
from backend.app.models import Analysis, Deployment, PullRequest, now
from backend.app.services.risk import is_regression
from ml.features.definitions import FEATURE_NAMES, OBSERVATION_DAYS, TARGET


def export(org_id: int) -> pd.DataFrame:
    rows = []
    with new_session() as db:
        deployments = db.scalars(select(Deployment).where(
            Deployment.org_id == org_id, Deployment.is_synthetic.is_(False), Deployment.pull_request_id.is_not(None),
            Deployment.deployed_at < now() - timedelta(days=OBSERVATION_DAYS)).order_by(Deployment.deployed_at))
        for d in deployments:
            analysis = db.scalar(select(Analysis).where(
                Analysis.pull_request_id == d.pull_request_id, Analysis.features.is_not(None),
                Analysis.completed_at <= d.deployed_at).order_by(Analysis.id.desc()).limit(1))
            if analysis is None:
                continue  # never analyzed before release, so there are no honest features
            rows.append({
                "data_source": "observed", "is_synthetic": False,
                "pull_request_id": db.get(PullRequest, d.pull_request_id).number, "repository_id": d.repository_id,
                "commit_sha": d.commit_sha, "deployed_at": d.deployed_at.isoformat(),
                **{name: analysis.features.get(name) for name in FEATURE_NAMES}, TARGET: int(is_regression(d)),
            })
    return pd.DataFrame(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    frame = export(args.org)
    if frame.empty:
        raise SystemExit("No labelled deployment yet. Record deployments and wait for the 7-day window to close.")
    frame.to_csv(args.output, index=False)
    print(f"{len(frame)} observed rows, {int(frame[TARGET].sum())} regressions -> {args.output}")
