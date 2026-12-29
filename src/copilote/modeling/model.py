"""The trained bundle: estimator, calibrator, threshold and monitoring reference."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import shap
from numpy.typing import NDArray
from sklearn.linear_model import LogisticRegression

from copilote.modeling.features import FEATURES

Array = NDArray[Any]


def raw_scores(estimator: Any, matrix: Array) -> Array:
    """Higher means more suspicious, for supervised and anomaly models alike."""
    if hasattr(estimator, "predict_proba"):
        return np.asarray(estimator.predict_proba(matrix)[:, 1])
    return np.asarray(-estimator.score_samples(matrix))


def _logit(scores: Array) -> Array:
    clipped = np.clip(scores, 1e-6, 1 - 1e-6)
    return np.log(clipped / (1 - clipped)).reshape(-1, 1)


class Calibrator:
    """Platt scaling on the logit: monotonic, so it never changes the ranking."""

    def __init__(self, scores: Array, labels: Array) -> None:
        self.model = LogisticRegression(C=1e6).fit(_logit(scores), labels)

    def __call__(self, scores: Array) -> Array:
        return np.asarray(self.model.predict_proba(_logit(scores))[:, 1])


@dataclass
class Bundle:
    name: str
    version: str
    estimator: Any
    calibrator: Calibrator
    threshold: float
    reference: dict[str, dict[str, list[float]]]
    _explainer: Any = field(default=None, repr=False)

    def probability(self, row: Mapping[str, float]) -> float:
        return float(self.probabilities(to_matrix([row]))[0])

    def probabilities(self, matrix: Array) -> Array:
        return self.calibrator(raw_scores(self.estimator, matrix))

    def explain(self, row: Mapping[str, float], top: int = 5) -> list[dict[str, Any]]:
        """SHAP contributions of the underlying tree model (positive raises the risk)."""
        if self._explainer is None:
            self._explainer = shap.TreeExplainer(self.estimator)
        values = np.asarray(self._explainer.shap_values(to_matrix([row])))
        # Random forests return one column per class; keep the fraud class.
        contributions = values[0, :, 1] if values.ndim == 3 else values[0]
        order = np.argsort(-np.abs(contributions))[:top]
        names = list(FEATURES)
        return [
            {
                "feature": names[i],
                "label": FEATURES[names[i]],
                "value": round(float(row[names[i]]), 2),
                "contribution": round(float(contributions[i]), 4),
            }
            for i in order
        ]

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        explainer, self._explainer = self._explainer, None
        joblib.dump(self, path)
        self._explainer = explainer

    @staticmethod
    def load(path: Path) -> "Bundle":
        # joblib is pickle: only ever load a bundle that this project's pipeline produced.
        bundle = joblib.load(path)
        if not isinstance(bundle, Bundle):
            raise TypeError(f"{path} is not a model bundle")
        return bundle


def to_matrix(rows: list[Mapping[str, float]] | list[dict[str, float]]) -> Array:
    return np.array([[row[name] for name in FEATURES] for row in rows], dtype=float)
