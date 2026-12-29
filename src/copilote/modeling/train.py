"""Training pipeline: time split, model comparison, calibration, threshold, report."""

import json
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    IsolationForest,
    RandomForestClassifier,
)
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler

from copilote.data.generator import START, Dataset
from copilote.domain import format_time
from copilote.modeling import drift, evaluate, rules
from copilote.modeling.features import FEATURES, build_matrix
from copilote.modeling.model import Bundle, Calibrator, raw_scores, to_matrix

log = logging.getLogger(__name__)

# Chronological shares of the period. The test window contains the deliberate drift.
SPLITS = {"train": 0.60, "calibration": 0.75, "validation": 0.85, "test": 1.0}
# Only tree models are eligible for serving: the explanations rely on TreeExplainer.
SERVABLE = ("random_forest", "gradient_boosting")


def split_indices(times: list[str], days: int) -> dict[str, np.ndarray]:
    stamps = np.array(times)
    result, previous = {}, format_time(START)
    for name, share in SPLITS.items():
        end = format_time(START + timedelta(days=int(days * share)))
        result[name] = np.flatnonzero((stamps >= previous) & (stamps < end))
        previous = end
    return result


def candidates(seed: int) -> dict[str, Any]:
    return {
        "logistic_regression": make_pipeline(
            # Amounts, speeds and delays are heavy-tailed: compress them before scaling.
            FunctionTransformer(np.log1p),
            StandardScaler(),
            LogisticRegression(class_weight="balanced", max_iter=2000),
        ),
        "random_forest": RandomForestClassifier(
            n_estimators=120,
            min_samples_leaf=5,
            class_weight="balanced_subsample",
            random_state=seed,
            n_jobs=-1,
        ),
        "gradient_boosting": HistGradientBoostingClassifier(
            learning_rate=0.05,
            max_iter=200,
            max_leaf_nodes=15,
            min_samples_leaf=50,
            l2_regularization=1.0,
            early_stopping=False,
            random_state=seed,
        ),
        # Unsupervised: never sees a label.
        "isolation_forest": IsolationForest(n_estimators=150, random_state=seed, n_jobs=-1),
    }


def train(
    dataset: Dataset,
    bundle_path: Path,
    report_dir: Path,
    seed: int = 42,
    alerts_per_day: int = 20,
    tracking_uri: str | None = None,
) -> dict[str, Any]:
    rows = build_matrix(dataset.customers, dataset.merchants, dataset.transactions)
    matrix = to_matrix(rows)
    labels = np.array([int(t.transaction_id in dataset.fraud) for t in dataset.transactions])
    amounts = np.array([t.amount for t in dataset.transactions])
    days = np.array([t.occurred_at[:10] for t in dataset.transactions])
    parts = split_indices([t.occurred_at for t in dataset.transactions], dataset.days)
    fit, calib, valid, test = (parts[name] for name in SPLITS)
    for name, index in parts.items():
        if labels[index].sum() == 0:
            raise ValueError(f"no fraud in the {name} window: generate more data")

    estimators: dict[str, Any] = {}
    validation: dict[str, float] = {}
    test_scores = {"rules": np.array([rules.score(rows[i]) for i in test])}
    for name, estimator in candidates(seed).items():
        estimator.fit(matrix[fit], labels[fit])
        estimators[name] = estimator
        validation[name] = float(
            average_precision_score(labels[valid], raw_scores(estimator, matrix[valid]))
        )
        test_scores[name] = raw_scores(estimator, matrix[test])
        log.info("%s: validation PR-AUC %.3f", name, validation[name])

    # The model is chosen on validation data only; the test window is read once, to report.
    selected = max(SERVABLE, key=lambda n: validation[n])
    estimator = estimators[selected]
    calibrator = Calibrator(raw_scores(estimator, matrix[calib]), labels[calib])
    valid_probabilities = calibrator(raw_scores(estimator, matrix[valid]))
    threshold = evaluate.best_threshold(labels[valid], valid_probabilities, amounts[valid])
    probabilities = calibrator(test_scores[selected])

    models = {
        name: evaluate.ranking_metrics(labels[test], score, days[test], alerts_per_day)
        for name, score in test_scores.items()
    }
    intervals = evaluate.bootstrap_pr_auc(labels[test], test_scores, reference=selected)
    for name, values in models.items():
        values.update({f"pr_auc_{k}": v for k, v in intervals[name].items()})
        if name in validation:
            values["validation_pr_auc"] = validation[name]

    rule_alerts = evaluate.budget_mask(test_scores["rules"], days[test], alerts_per_day)
    policies = {
        "aucune_alerte": np.zeros(len(test), dtype=bool),
        "regles_au_budget": rule_alerts,
        "modele_au_budget": evaluate.budget_mask(probabilities, days[test], alerts_per_day),
        "modele_seuil_cout": probabilities >= threshold,
        "modele_perte_attendue": evaluate.amount_aware_alerts(probabilities, amounts[test]),
    }
    decisions = {
        name: {
            "cost": evaluate.cost(labels[test], alerts, amounts[test]),
            "alerts_per_day": float(alerts.sum() / len(np.unique(days[test]))),
            "recall": float(labels[test][alerts].sum() / labels[test].sum()),
        }
        for name, alerts in policies.items()
    }
    by_pattern = {}
    model_alerts = policies["modele_au_budget"]
    patterns = np.array(
        [dataset.fraud.get(dataset.transactions[i].transaction_id, "") for i in test]
    )
    for pattern in sorted(set(patterns) - {""}):
        mask = patterns == pattern
        by_pattern[str(pattern)] = {
            "count": int(mask.sum()),
            "recall_model": float(model_alerts[mask].mean()),
            "recall_rules": float(rule_alerts[mask].mean()),
        }

    reference = {
        name: drift.reference_profile(matrix[fit, column]) for column, name in enumerate(FEATURES)
    }
    valid_reference = drift.reference_profile(calibrator(raw_scores(estimator, matrix[valid])))
    monitoring = {
        name: drift.psi(reference[name], matrix[test, column])
        for column, name in enumerate(FEATURES)
        # Account age grows with the calendar by construction: it would always "drift".
        if name != "account_age_days"
    }
    monitoring["score"] = drift.psi(valid_reference, probabilities)
    reference["score"] = valid_reference

    # Global importance by permutation on validation data, model-agnostic.
    importance = permutation_pr_auc(estimator, matrix[valid], labels[valid], seed)

    version = f"{selected}-s{seed}-n{len(dataset.transactions)}"
    Bundle(selected, version, estimator, calibrator, threshold, reference).save(bundle_path)

    metrics: dict[str, Any] = {
        "version": version,
        "seed": seed,
        "alerts_per_day": alerts_per_day,
        "rows": {name: int(len(index)) for name, index in parts.items()},
        "frauds": {name: int(labels[index].sum()) for name, index in parts.items()},
        "selected": selected,
        "threshold": threshold,
        "models": models,
        "calibration": {
            "uncalibrated": evaluate.probability_metrics(labels[test], test_scores[selected]),
            "calibrated": evaluate.probability_metrics(labels[test], probabilities),
            "reliability": evaluate.reliability_table(labels[test], probabilities),
        },
        "decisions": decisions,
        "recall_by_pattern": by_pattern,
        "importance": importance,
        "drift": {k: {"psi": v, "status": drift.status(v)} for k, v in monitoring.items()},
    }
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    if tracking_uri:
        track(metrics, estimators, tracking_uri, report_dir)
    return metrics


def permutation_pr_auc(
    estimator: Any, matrix: np.ndarray, labels: np.ndarray, seed: int, repeats: int = 3
) -> dict[str, float]:
    """Drop in PR-AUC when one feature is shuffled: how much the model relies on it."""
    rng = np.random.default_rng(seed)
    base = average_precision_score(labels, raw_scores(estimator, matrix))
    result = {}
    for column, name in enumerate(FEATURES):
        drops = []
        for _ in range(repeats):
            shuffled = matrix.copy()
            rng.shuffle(shuffled[:, column])
            drops.append(base - average_precision_score(labels, raw_scores(estimator, shuffled)))
        result[name] = float(np.mean(drops))
    return dict(sorted(result.items(), key=lambda item: -item[1]))


def track(
    metrics: dict[str, Any], estimators: dict[str, Any], tracking_uri: str, report_dir: Path
) -> None:
    """One MLflow run per candidate, plus the rules baseline."""
    import mlflow

    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment("fraude")
    for name, values in metrics["models"].items():
        with mlflow.start_run(run_name=name):
            mlflow.log_param("seed", metrics["seed"])
            mlflow.log_param("selected", name == metrics["selected"])
            if name in estimators:
                params = estimators[name].get_params(deep=False)
                mlflow.log_params(
                    {k: v for k, v in params.items() if isinstance(v, (int, float, str, bool))}
                )
            mlflow.log_metrics(values)
            if name == metrics["selected"]:
                mlflow.log_metrics(metrics["calibration"]["calibrated"])
                mlflow.log_artifact(str(report_dir / "metrics.json"))
