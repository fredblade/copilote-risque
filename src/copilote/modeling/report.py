"""Turn metrics.json into a short French results report."""

from typing import Any

MODEL_NAMES = {
    "rules": "Règles métier",
    "logistic_regression": "Régression logistique",
    "random_forest": "Forêt aléatoire",
    "gradient_boosting": "Gradient boosting",
    "isolation_forest": "Isolation Forest (anomalies)",
}
POLICY_NAMES = {
    "aucune_alerte": "Ne rien faire",
    "regles_au_budget": "Règles, au budget d'alertes",
    "modele_au_budget": "Modèle, au budget d'alertes",
    "modele_seuil_cout": "Modèle, seuil de coût (validation)",
    "modele_perte_attendue": "Modèle, perte attendue > coût de revue",
}


def markdown(metrics: dict[str, Any]) -> str:
    rows = metrics["rows"]
    frauds = metrics["frauds"]
    lines = [
        "# Résultats (données synthétiques)",
        "",
        "Généré par `copilote train`. Ces chiffres ne disent rien de la fraude réelle.",
        "",
        "Découpage chronologique : "
        + ", ".join(f"{k} {rows[k]} lignes ({frauds[k]} fraudes)" for k in rows)
        + ".",
        "",
        f"Modèle retenu (PR-AUC de validation) : **{MODEL_NAMES[metrics['selected']]}**.",
        "",
        f"## Comparaison sur la période de test ({metrics['alerts_per_day']} alertes par jour)",
        "",
        "| Approche | PR-AUC | IC 95 % | Rappel au budget | Précision au budget | ROC-AUC |",
        "|---|---|---|---|---|---|",
    ]
    for name, m in metrics["models"].items():
        lines.append(
            f"| {MODEL_NAMES[name]} | {m['pr_auc']:.3f} | "
            f"[{m['pr_auc_low']:.3f} ; {m['pr_auc_high']:.3f}] | {m['recall_at_budget']:.1%} | "
            f"{m['precision_at_budget']:.1%} | {m['roc_auc']:.3f} |"
        )
    calibration = metrics["calibration"]
    lines += [
        "",
        "## Calibration (modèle retenu, test)",
        "",
        "| | Score de Brier | Erreur de calibration (ECE) |",
        "|---|---|---|",
        f"| Avant | {calibration['uncalibrated']['brier']:.5f} | "
        f"{calibration['uncalibrated']['ece']:.5f} |",
        f"| Après (Platt) | {calibration['calibrated']['brier']:.5f} | "
        f"{calibration['calibrated']['ece']:.5f} |",
        "",
        "## Décision et coût (test)",
        "",
        "Coût = montant + 25 $ par fraude manquée, 6 $ par alerte examinée.",
        "",
        "| Politique | Coût total | Alertes/jour | Rappel |",
        "|---|---|---|---|",
    ]
    for name, d in metrics["decisions"].items():
        total = f"{d['cost']:,.0f}".replace(",", " ")  # French thousands separator
        lines.append(
            f"| {POLICY_NAMES[name]} | {total} $ | {d['alerts_per_day']:.1f} | {d['recall']:.1%} |"
        )
    lines += [
        "",
        "## Rappel par type de fraude (au budget)",
        "",
        "| Scénario | Cas | Modèle | Règles |",
        "|---|---|---|---|",
    ]
    for name, p in metrics["recall_by_pattern"].items():
        lines.append(
            f"| {name} | {p['count']} | {p['recall_model']:.1%} | {p['recall_rules']:.1%} |"
        )
    lines += ["", "## Variables les plus utiles (permutation, baisse de PR-AUC)", ""]
    lines += [f"- `{k}` : {v:.3f}" for k, v in list(metrics["importance"].items())[:6]]
    lines += [
        "",
        "## Dérive (PSI, entraînement → test)",
        "",
        "| Variable | PSI | État |",
        "|---|---|---|",
    ]
    for name, d in sorted(metrics["drift"].items(), key=lambda item: -item[1]["psi"])[:6]:
        lines.append(f"| {name} | {d['psi']:.3f} | {d['status']} |")
    return "\n".join(lines) + "\n"
