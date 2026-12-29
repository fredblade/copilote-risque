"""Metrics for rare-event detection: ranking, alert budget, cost and calibration."""

from typing import Any

import numpy as np
from numpy.typing import NDArray
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

Array = NDArray[Any]

REVIEW_COST = 6.0  # analyst time and customer friction for one alert, in dollars
CHARGEBACK_FEE = 25.0  # fixed cost added to the amount of a missed fraud


def budget_mask(scores: Array, days: Array, per_day: int) -> Array:
    """Alert the `per_day` highest scores of each day: the analysts' real capacity."""
    mask = np.zeros(len(scores), dtype=bool)
    for day in np.unique(days):
        index = np.flatnonzero(days == day)
        order = np.argsort(-scores[index], kind="stable")
        mask[index[order[:per_day]]] = True
    return mask


def cost(labels: Array, alerts: Array, amounts: Array) -> float:
    missed = (labels == 1) & ~alerts
    return float(np.sum(amounts[missed] + CHARGEBACK_FEE) + REVIEW_COST * np.sum(alerts))


def best_threshold(labels: Array, probabilities: Array, amounts: Array) -> float:
    """Single probability threshold minimising total cost (chosen on validation data)."""
    candidates = np.unique(np.quantile(probabilities, np.linspace(0.90, 1.0, 400)))
    totals = [cost(labels, probabilities >= t, amounts) for t in candidates]
    return float(candidates[int(np.argmin(totals))])


def amount_aware_alerts(probabilities: Array, amounts: Array) -> Array:
    """Alert when the expected loss exceeds the review cost (needs calibrated probabilities)."""
    return probabilities * (amounts + CHARGEBACK_FEE) > REVIEW_COST


def expected_calibration_error(labels: Array, probabilities: Array, bins: int = 10) -> float:
    """Average gap between predicted and observed fraud rate, on equal-count bins."""
    return float(
        sum(
            row["count"] * abs(row["predicted"] - row["observed"])
            for row in reliability_table(labels, probabilities, bins)
        )
        / len(labels)
    )


def reliability_table(
    labels: Array, probabilities: Array, bins: int = 10
) -> list[dict[str, float]]:
    order = np.argsort(probabilities, kind="stable")
    return [
        {
            "count": float(len(chunk)),
            "predicted": float(probabilities[chunk].mean()),
            "observed": float(labels[chunk].mean()),
        }
        for chunk in np.array_split(order, bins)
        if len(chunk)
    ]


def ranking_metrics(labels: Array, scores: Array, days: Array, per_day: int) -> dict[str, float]:
    alerts = budget_mask(scores, days, per_day)
    hits = float(np.sum(labels[alerts]))
    return {
        "pr_auc": float(average_precision_score(labels, scores)),
        "roc_auc": float(roc_auc_score(labels, scores)),
        "recall_at_budget": hits / max(float(labels.sum()), 1.0),
        "precision_at_budget": hits / max(float(alerts.sum()), 1.0),
    }


def probability_metrics(labels: Array, probabilities: Array) -> dict[str, float]:
    return {
        "brier": float(brier_score_loss(labels, probabilities)),
        "ece": expected_calibration_error(labels, probabilities),
    }


def bootstrap_pr_auc(
    labels: Array, scores: dict[str, Array], reference: str, rounds: int = 300, seed: int = 0
) -> dict[str, dict[str, float]]:
    """95 % intervals for PR-AUC, and for each model's paired difference with `reference`."""
    rng = np.random.default_rng(seed)
    values: dict[str, list[float]] = {name: [] for name in scores}
    for _ in range(rounds):
        sample = rng.integers(0, len(labels), len(labels))
        for name, score in scores.items():
            values[name].append(float(average_precision_score(labels[sample], score[sample])))
    result = {}
    for name, series in values.items():
        difference = np.array(series) - np.array(values[reference])
        low, high = np.percentile(series, [2.5, 97.5])
        diff_low, diff_high = np.percentile(difference, [2.5, 97.5])
        result[name] = {
            "low": float(low),
            "high": float(high),
            "diff_low": float(diff_low),
            "diff_high": float(diff_high),
        }
    return result
