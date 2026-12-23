"""Generate the SIMULATED deployment dataset.

Outcomes come from an equation written by the developers, plus noise. A model trained on this file
learns that equation. Its metrics say the pipeline works; they say nothing about real deployments.

    python -m ml.data.simulate
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

from ml.features.definitions import OBSERVATION_DAYS, TARGET

OUTPUT = Path(__file__).parent / "simulated_deployments.csv"
CATEGORIES = ["database", "integration", "performance", "logic", "configuration"]


def simulate(rows: int = 6000, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    n_components = 60
    fragility = rng.normal(0, 0.8, n_components)  # hidden: visible to the model only through history
    critical = np.round(rng.beta(1.2, 2.5, n_components), 2)
    fan_in = rng.poisson(rng.gamma(1.5, 2.5, n_components))
    popularity = rng.dirichlet(np.ones(n_components) * 0.6)
    deployed = pd.Timestamp("2025-01-01", tz="UTC") + pd.to_timedelta(np.sort(rng.uniform(0, 540, rows)), unit="D")

    history: list[list[tuple[pd.Timestamp, int]]] = [[] for _ in range(n_components)]
    touched: list[list[pd.Timestamp]] = [[] for _ in range(n_components)]
    window, quarter = pd.Timedelta(days=OBSERVATION_DAYS), pd.Timedelta(days=90)
    records = []
    for i, when in enumerate(deployed):
        c = rng.choice(n_components, p=popularity)
        files = 1 + rng.poisson(rng.gamma(1.2, 2.5))
        lines = int(files * rng.lognormal(2.8, 0.9)) + 1
        complexity = 1 + rng.poisson(3 + min(lines / 80, 12))
        dependencies = rng.binomial(max(fan_in[c], 1), 0.8)
        coverage = float(np.clip(rng.beta(5, 2) - 0.1 * fragility[c], 0, 1))
        frequency = sum(t > when - quarter for t in touched[c])
        # Only outcomes whose observation window had closed are knowable at this moment.
        known = [y for t, y in history[c] if t + window < when]
        failure_rate = sum(known) / len(known) if len(known) >= 5 else np.nan

        logit = (
            -5.6 + 0.45 * np.log1p(lines) + 0.05 * complexity + 0.12 * dependencies + 1.1 * critical[c]
            + 0.8 * fragility[c] - 1.6 * (coverage - 0.7) + 0.6 * (critical[c] > 0.5) * (dependencies > 4)
            + rng.normal(0, 0.7)
        )
        outcome = int(rng.random() < 1 / (1 + np.exp(-logit)))
        history[c].append((when, outcome))
        touched[c].append(when)
        records.append(
            {
                "data_source": "simulated",
                "is_synthetic": True,
                "pull_request_id": f"SIM-{i + 1}",
                "repository_id": f"sim-repo-{c % 6}",
                "commit_sha": hashlib.sha1(f"{seed}-{i}".encode()).hexdigest(),
                "deployed_at": when.isoformat(),
                "changed_components": f"component-{c}",
                "files_changed": files,
                "lines_changed": lines,
                "max_complexity": complexity,
                "dependency_count": dependencies,
                "criticality": critical[c],
                "historical_failure_rate": None if np.isnan(failure_rate) else round(failure_rate, 4),
                "historical_incident_count": sum(known),
                "test_coverage": round(coverage, 3) if rng.random() < 0.6 else None,
                "change_frequency": frequency,
                TARGET: outcome,
                "incident_category": rng.choice(CATEGORIES) if outcome else None,
            }
        )
    return pd.DataFrame(records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=6000)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    frame = simulate(args.rows, args.seed)
    frame.to_csv(OUTPUT, index=False)
    print(f"{len(frame)} simulated rows, {frame[TARGET].mean():.1%} positive -> {OUTPUT}")
