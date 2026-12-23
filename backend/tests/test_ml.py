import numpy as np
import pandas as pd
import pytest

from ml import heuristic
from ml.data.simulate import simulate
from ml.drift import drift, reference_bins
from ml.features.definitions import FEATURE_NAMES, OBSERVATION_DAYS, TARGET, criticality
from ml.registry import current_model
from ml.training.train import time_split, train


@pytest.fixture(scope="module")
def frame():
    return simulate(1500, seed=1)


def test_every_simulated_row_is_labelled(frame):
    assert frame.is_synthetic.all() and set(frame.data_source) == {"simulated"}
    pd.testing.assert_frame_equal(frame.head(50), simulate(1500, seed=1).head(50))


def test_history_feature_only_uses_closed_windows(frame):
    when = pd.to_datetime(frame.deployed_at, format="ISO8601")
    for i in range(200, 1500, 100):
        row = frame.iloc[i]
        known = frame[
            (frame.changed_components == row.changed_components)
            & (when + pd.Timedelta(days=OBSERVATION_DAYS) < when.iloc[i])
        ]
        assert row.historical_incident_count == known[TARGET].sum()


def test_split_is_ordered_with_a_label_gap(frame):
    parts, gap = time_split(frame), pd.Timedelta(days=OBSERVATION_DAYS)
    assert parts["train"].deployed_at.max() + gap < parts["validation"].deployed_at.min()
    assert parts["validation"].deployed_at.max() + gap < parts["test"].deployed_at.min()


def test_training_refuses_mixed_sources(tmp_path, frame):
    mixed = frame.copy()
    mixed.loc[:10, "data_source"] = "observed"
    mixed.to_csv(tmp_path / "d.csv", index=False)
    with pytest.raises(SystemExit, match="mix"):
        train(tmp_path / "d.csv", tmp_path)


def test_registered_model_explains_itself_and_admits_its_data():
    features = dict.fromkeys(FEATURE_NAMES, 1.0) | {"test_coverage": None}
    result = current_model().predict(features)
    assert 0 <= result["probability"] <= 1
    assert result["is_synthetic"] is True
    assert {f["feature"] for f in result["factors"]} == set(FEATURE_NAMES)


def test_heuristic_is_monotonic_and_zero_without_signals():
    assert heuristic.score({})["score"] == 0
    low = heuristic.score({"criticality": 1.0})
    assert heuristic.score({"criticality": 1.0, "dependency_count": 4})["score"] > low["score"]


def test_criticality_matches_whole_words_and_respects_configuration():
    assert criticality(["services/payment_service"], None)[0] == 1.0
    assert criticality(["core/authoring"], None)[0] == 0.0
    assert criticality(["core/ledger"], {"core/*": 0.9}) == (0.9, "core/ledger")


def test_drift_detects_shift_only_when_present():
    rng = np.random.default_rng(0)
    train_values = rng.poisson(2, 5000).astype(float)
    metadata = {"reference": {"files_changed": reference_bins(train_values)}}
    same = [{"files_changed": v} for v in rng.poisson(2, 500)]
    moved = [{"files_changed": v} for v in rng.poisson(12, 500)]
    assert drift(metadata, same)["status"] == "stable"
    assert drift(metadata, moved)["status"] == "shifted"
    assert drift(metadata, same[:5])["status"] == "insufficient_data"
