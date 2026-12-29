import json

import numpy as np

from copilote.config import Settings
from copilote.data.generator import Dataset
from copilote.modeling import drift, evaluate, gate
from copilote.modeling.model import Bundle, Calibrator
from copilote.modeling.train import split_indices


def test_splits_are_chronological_and_disjoint(small_dataset: Dataset) -> None:
    times = [t.occurred_at for t in small_dataset.transactions]
    parts = list(split_indices(times, small_dataset.days).values())
    assert sum(len(p) for p in parts) == len(times)
    for earlier, later in zip(parts, parts[1:], strict=False):
        assert max(times[i] for i in earlier) < min(times[i] for i in later)


def test_budget_is_applied_per_day() -> None:
    scores = np.array([0.9, 0.8, 0.1, 0.2, 0.7, 0.6])
    days = np.array(["a", "a", "a", "b", "b", "b"])
    mask = evaluate.budget_mask(scores, days, per_day=1)
    assert mask.tolist() == [True, False, False, False, True, False]


def test_cost_counts_missed_amounts_and_reviews() -> None:
    labels = np.array([1, 0, 1])
    alerts = np.array([False, True, True])
    amounts = np.array([100.0, 50.0, 10.0])
    assert evaluate.cost(labels, alerts, amounts) == 125.0 + 2 * evaluate.REVIEW_COST


def test_calibration_does_not_change_the_ranking() -> None:
    rng = np.random.default_rng(0)
    scores = rng.random(2000)
    labels = (rng.random(2000) < scores * 0.2).astype(int)
    calibrated = Calibrator(scores, labels)(scores)
    assert (np.argsort(calibrated) == np.argsort(scores)).all()
    assert evaluate.expected_calibration_error(labels, calibrated) < 0.05


def test_psi_flags_a_shifted_distribution() -> None:
    rng = np.random.default_rng(0)
    profile = drift.reference_profile(rng.normal(0, 1, 5000))
    assert drift.status(drift.psi(profile, rng.normal(0, 1, 5000))) == "stable"
    assert drift.status(drift.psi(profile, rng.normal(1.5, 1, 5000))) == "alerte"
    binary = drift.reference_profile((rng.random(5000) < 0.1).astype(float))
    assert drift.psi(binary, (rng.random(5000) < 0.6).astype(float)) > drift.ALERT


def test_training_writes_metrics_and_an_explainable_bundle(trained: Settings) -> None:
    report = trained.data_dir / "reports" / "metrics.json"
    metrics = json.loads(report.read_text(encoding="utf-8"))
    assert set(metrics["models"]) >= {"rules", "isolation_forest", metrics["selected"]}
    assert metrics["models"][metrics["selected"]]["pr_auc"] > metrics["models"]["rules"]["pr_auc"]
    bundle = Bundle.load(trained.bundle_path)
    row = dict.fromkeys(bundle.reference.keys() - {"score"}, 0.0)
    assert 0 <= bundle.probability(row) <= 1
    assert len(bundle.explain(row, top=3)) == 3


def test_gate_reports_each_failed_requirement() -> None:
    weak = {
        "selected": "m",
        "models": {
            "m": {"pr_auc": 0.2, "recall_at_budget": 0.3},
            "rules": {"pr_auc": 0.2},
        },
        "calibration": {"calibrated": {"ece": 0.5}},
    }
    assert len(gate.check(weak)) == 4
