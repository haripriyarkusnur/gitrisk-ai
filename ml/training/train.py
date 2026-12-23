"""Train, compare, calibrate and register the risk model.

    python -m ml.training.train [--data path.csv] [--no-mlflow]

Split is by deployment time: oldest 60% train, next 20% validation, newest 20% test, with a gap of one
observation window before each boundary so no training label depends on events inside a later split.
Validation is used for model choice, calibration and the decision threshold. Test is scored once.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler
from xgboost import XGBClassifier

from ml import heuristic
from ml.data.simulate import OUTPUT
from ml.drift import reference_bins
from ml.evaluation.metrics import best_f1_threshold, evaluate
from ml.explain import contributions
from ml.features.definitions import (
    FEATURE_NAMES,
    FEATURE_VERSION,
    FEATURES,
    OBSERVATION_DAYS,
    TARGET,
    TARGET_DEFINITION,
)

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "ml" / "models"
SEED = 7


def time_split(frame: pd.DataFrame) -> dict[str, pd.DataFrame]:
    frame = frame.assign(deployed_at=pd.to_datetime(frame.deployed_at, utc=True, format="ISO8601"))
    frame = frame.sort_values("deployed_at", kind="stable")
    first, second = (frame.deployed_at.iloc[int(len(frame) * q)] for q in (0.6, 0.8))
    gap, when = pd.Timedelta(days=OBSERVATION_DAYS), frame.deployed_at
    return {
        "train": frame[when < first - gap],
        "validation": frame[(when >= first) & (when < second - gap)],
        "test": frame[when >= second],
    }


def candidates(y_train: np.ndarray) -> dict:
    weight = (y_train == 0).sum() / max((y_train == 1).sum(), 1)
    return {
        "logistic_regression": make_pipeline(
            SimpleImputer(strategy="median", add_indicator=True),
            FunctionTransformer(np.log1p, feature_names_out="one-to-one"),
            StandardScaler(),
            LogisticRegression(class_weight="balanced", max_iter=1000),
        ),
        "xgboost": XGBClassifier(
            n_estimators=250, max_depth=3, learning_rate=0.04, subsample=0.8, colsample_bytree=0.8,
            min_child_weight=10, reg_lambda=5, scale_pos_weight=weight, random_state=SEED, n_jobs=4,
        ),
    }


def train(data: Path = OUTPUT, registry: Path = REGISTRY) -> dict:
    raw = data.read_bytes()
    frame = pd.read_csv(data)
    sources = sorted(frame.data_source.unique())
    if len(sources) != 1:
        raise SystemExit(f"Refusing to mix data sources in one model: {sources}")
    source = sources[0]
    if source != "observed" and not frame.is_synthetic.all():
        raise SystemExit("Rows from a simulated source must be flagged is_synthetic")

    parts = time_split(frame)
    x = {k: v[FEATURE_NAMES].to_numpy(dtype=float) for k, v in parts.items()}
    y = {k: v[TARGET].to_numpy(dtype=int) for k, v in parts.items()}
    for name, labels in y.items():
        if labels.sum() < 20:
            raise SystemExit(f"Only {labels.sum()} positive labels in the {name} split; too few to train or evaluate.")

    fitted, results = {}, {}
    for name, model in candidates(y["train"]).items():
        model.fit(x["train"], y["train"])
        calibrated = CalibratedClassifierCV(FrozenEstimator(model), method="sigmoid").fit(x["validation"], y["validation"])
        p_validation = calibrated.predict_proba(x["validation"])[:, 1]
        fitted[name] = (model, calibrated, best_f1_threshold(y["validation"], p_validation))
        results[name] = {
            "validation_pr_auc": round(float(average_precision_score(y["validation"], p_validation)), 4),
            "test": evaluate(y["test"], calibrated.predict_proba(x["test"])[:, 1], fitted[name][2]),
        }

    def heuristic_scores(part: str) -> np.ndarray:
        rows = parts[part][FEATURE_NAMES].astype(object).where(parts[part][FEATURE_NAMES].notna(), None)
        return np.array([heuristic.score(r)["score"] for r in rows.to_dict("records")])

    results["heuristic"] = {
        "validation_pr_auc": round(float(average_precision_score(y["validation"], heuristic_scores("validation"))), 4),
        "test": evaluate(
            y["test"], heuristic_scores("test"), best_f1_threshold(y["validation"], heuristic_scores("validation")),
            probabilistic=False,
        ),
    }

    chosen = max(fitted, key=lambda n: results[n]["validation_pr_auc"])
    model, calibrated, threshold = fitted[chosen]
    base_rate = float(y["train"].mean())
    background = x["train"][np.random.default_rng(SEED).choice(len(x["train"]), 100, replace=False)]
    shap_values = contributions(model, x["test"], background)

    fingerprint = hashlib.sha256(raw).hexdigest()
    created = datetime.now(UTC)
    version = f"{source}-{chosen.replace('_', '-')}-{created:%Y%m%d}-{fingerprint[:6]}"
    metadata = {
        "version": version,
        "algorithm": chosen,
        "created_at": created.isoformat(timespec="seconds"),
        "data_source": source,
        "is_synthetic": source != "observed",
        "data_sha256": fingerprint,
        "feature_version": FEATURE_VERSION,
        "features": FEATURES,
        "target": TARGET,
        "target_definition": TARGET_DEFINITION,
        "split": {
            k: {
                "rows": len(v), "positives": int(y[k].sum()), "from": v.deployed_at.min().date().isoformat(),
                "to": v.deployed_at.max().date().isoformat(),
            }
            for k, v in parts.items()
        },
        "levels": {"high": round(threshold, 4), "medium": round(min(base_rate, threshold), 4)},
        "results": results,
        "test_base_rate": round(float(y["test"].mean()), 4),
        "importance": dict(
            sorted(
                zip(FEATURE_NAMES, np.abs(shap_values).mean(axis=0).round(4).tolist(), strict=True), key=lambda kv: -kv[1]
            )
        ),
        "reference": {name: reference_bins(x["train"][:, i]) for i, name in enumerate(FEATURE_NAMES)},
        "limitations": [
            "Trained on simulated outcomes. The metrics show the pipeline works and do not estimate performance "
            "on real deployments."
        ]
        if source != "observed"
        else ["Valid only for organizations and periods similar to the training data."],
    }
    folder = registry / version
    folder.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": model, "calibrated": calibrated, "background": background}, folder / "model.joblib", compress=3)
    (folder / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    (registry / "CURRENT").write_text(version + "\n", encoding="utf-8")
    return metadata


def log_to_mlflow(metadata: dict) -> None:
    import mlflow

    mlflow.set_tracking_uri(f"sqlite:///{(ROOT / 'mlruns.db').as_posix()}")
    if mlflow.get_experiment_by_name("deployment-risk") is None:
        mlflow.create_experiment("deployment-risk", artifact_location=(ROOT / "mlartifacts").as_uri())
    mlflow.set_experiment("deployment-risk")
    for name, result in metadata["results"].items():
        with mlflow.start_run(run_name=f"{metadata['version']}/{name}"):
            mlflow.set_tags({"data_source": metadata["data_source"], "selected": name == metadata["algorithm"]})
            mlflow.log_params(
                {"algorithm": name, "feature_version": metadata["feature_version"], "data_sha256": metadata["data_sha256"]}
            )
            mlflow.log_metrics({f"test_{k}": v for k, v in result["test"].items() if isinstance(v, float)})
            mlflow.log_metric("validation_pr_auc", result["validation_pr_auc"])
            if name == metadata["algorithm"]:
                mlflow.log_artifacts(str(REGISTRY / metadata["version"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=OUTPUT)
    parser.add_argument("--no-mlflow", action="store_true")
    args = parser.parse_args()
    summary = train(args.data)
    if not args.no_mlflow:
        log_to_mlflow(summary)
    print(f"{summary['version']}  (test base rate {summary['test_base_rate']:.1%}, data: {summary['data_source']})")
    for label, row in summary["results"].items():
        t = row["test"]
        print(
            f"  {label:20} PR-AUC {t['pr_auc']:.3f} [{t['pr_auc_low']:.3f}, {t['pr_auc_high']:.3f}]  "
            f"P {t['precision']:.2f}  R {t['recall']:.2f}  F1 {t['f1']:.2f}  ECE {t.get('ece', '-')}"
        )
