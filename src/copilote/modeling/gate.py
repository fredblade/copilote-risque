"""Model quality gate: CI fails if a new model does not meet these minimums."""

from typing import Any

MIN_PR_AUC = 0.45
MIN_RECALL_AT_BUDGET = 0.60
MAX_ECE = 0.01
MIN_LIFT_OVER_RULES = 1.2


def check(metrics: dict[str, Any]) -> list[str]:
    """Return the list of failed requirements (empty when the model is acceptable)."""
    selected = metrics["models"][metrics["selected"]]
    baseline = metrics["models"]["rules"]
    ece = metrics["calibration"]["calibrated"]["ece"]
    requirements = [
        (selected["pr_auc"] >= MIN_PR_AUC, f"PR-AUC {selected['pr_auc']:.3f} < {MIN_PR_AUC}"),
        (
            selected["recall_at_budget"] >= MIN_RECALL_AT_BUDGET,
            f"recall at budget {selected['recall_at_budget']:.3f} < {MIN_RECALL_AT_BUDGET}",
        ),
        (ece <= MAX_ECE, f"calibration error {ece:.4f} > {MAX_ECE}"),
        (
            selected["pr_auc"] >= MIN_LIFT_OVER_RULES * baseline["pr_auc"],
            f"PR-AUC is not {MIN_LIFT_OVER_RULES}x the rules baseline ({baseline['pr_auc']:.3f})",
        ),
    ]
    return [message for passed, message in requirements if not passed]
