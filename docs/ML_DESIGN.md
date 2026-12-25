# Machine learning design

**Status: the registered model was trained on simulated outcomes. Its metrics show that the pipeline works. They say nothing about accuracy on real deployments. The application therefore ignores it and serves only models trained on observed outcomes.**

## Target

`regression_within_7d` is 1 when a deployment containing the change is linked to a production incident or rollback that started within 7 days, otherwise 0. Only deployments older than 7 days are labelled. Reverted commits and failed CI runs are not failures by themselves.

## Features (`features-v1`)

Defined once in `ml/features/definitions.py` and used by training and serving.

| Feature | Notes |
|---|---|
| `files_changed`, `lines_changed` | From GitHub |
| `max_complexity` | Highest cyclomatic complexity among changed functions |
| `dependency_count` | Components that depend on the change |
| `criticality` | Highest weight among affected components, from the repository's critical paths |
| `historical_failure_rate` | Needs 5 deployments whose 7-day window has closed, otherwise missing |
| `test_coverage` | Line coverage of the changed files, from CI uploads. Prefers the head commit, then the base commit, otherwise missing |
| `change_frequency` | Commits to the changed files in 90 days (first 10 files) |

Missing values stay missing. Logistic regression gets missing-value indicators, and XGBoost handles them natively.

## Simulated data

`ml/data/simulate.py` writes 6,000 rows over 18 months, 8.5% of them failures. A formula plus noise decides each outcome, so a model can only relearn that formula. Each row's failure history uses only outcomes already known at that time.

## Method

1. Split by time: oldest 60% train, next 20% validation, newest 20% test, with a 7-day gap before each boundary.
2. Weight classes to handle imbalance, then calibrate with a sigmoid on validation data.
3. Choose the model and decision threshold on validation data.
4. Score the test set once. Intervals come from 300 bootstrap samples.

## Results on simulated test data

1,200 rows, 8.3% failures. Random ranking scores a PR-AUC of 0.083.

| Method | PR-AUC (95% interval) | Precision | Recall | F1 | Calibration error |
|---|---|---|---|---|---|
| Logistic regression (registered) | 0.174 (0.126 to 0.253) | 0.23 | 0.20 | 0.21 | 0.016 |
| Fixed rules | 0.165 (0.122 to 0.231) | 0.18 | 0.26 | 0.21 | not a probability |
| XGBoost | 0.154 (0.107 to 0.225) | 0.14 | 0.23 | 0.18 | 0.023 |

All three beat random ranking. Their intervals overlap, so this test does not show that any one is better.

The rules also use signals that the simulated data does not contain: removed code that still has callers, changed code no test reaches, and uncovered lines. The table leaves those out.

## Explanations, versions and drift

- SHAP values, in log-odds of the uncalibrated model, explain each prediction.
- `ml/models/<version>/` holds the model and its metadata: data hash, feature version, splits, metrics, limitations. `CURRENT` names the active one. MLflow records every run.
- Drift compares the last 30 days of analyses with the training data (population stability index). Above 0.2 counts as a shift.

## Limitations

- No real outcome has been used.
- Observed labels depend on people linking incidents to deployments. Unlinked incidents become false negatives.
- The rule weights are engineering judgement and have not been fitted.

## Commands

```bash
uv sync --all-groups
uv run python -m ml.data.simulate
uv run python -m ml.training.train
uv run mlflow ui --backend-store-uri sqlite:///mlruns.db

# With real outcomes
uv run python -m ml.data.export_observed --org 1 --output observed.csv
uv run python -m ml.training.train --data observed.csv
```
