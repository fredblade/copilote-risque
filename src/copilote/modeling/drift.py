"""Drift monitoring with the Population Stability Index (PSI)."""

from typing import Any

import numpy as np
from numpy.typing import NDArray

WARNING = 0.1
ALERT = 0.25


def reference_profile(values: NDArray[Any], bins: int = 10) -> dict[str, list[float]]:
    """Bin edges and shares of the training data, stored with the model."""
    edges = np.unique(np.quantile(values, np.linspace(0, 1, bins + 1)[1:-1]))
    # A binary feature can have a single edge equal to its maximum: split between the values.
    if len(edges) <= 1:
        edges = np.array([(values.min() + values.max()) / 2])
    return {"edges": edges.tolist(), "shares": _shares(values, edges).tolist()}


def _shares(values: NDArray[Any], edges: NDArray[Any]) -> NDArray[Any]:
    counts = np.bincount(np.searchsorted(edges, values, side="right"), minlength=len(edges) + 1)
    return np.clip(counts / max(len(values), 1), 1e-4, None)


def psi(profile: dict[str, list[float]], values: NDArray[Any]) -> float:
    expected = np.array(profile["shares"])
    actual = _shares(values, np.array(profile["edges"]))
    return float(np.sum((actual - expected) * np.log(actual / expected)))


def status(value: float) -> str:
    if value >= ALERT:
        return "alerte"
    return "surveillance" if value >= WARNING else "stable"
