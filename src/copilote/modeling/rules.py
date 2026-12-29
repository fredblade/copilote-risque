"""Hand-written rules: the baseline any model has to beat."""

from collections.abc import Mapping

RULES: list[tuple[str, str, float]] = [
    # (feature, description, points)
    ("small_count_1h", "Au moins 3 petits montants en une heure", 3.0),
    ("speed_kmh", "Déplacement impossible (plus de 900 km/h)", 2.0),
    ("new_device", "Appareil inconnu et catégorie à risque", 2.0),
    ("amount_to_average", "Montant supérieur à 5 fois la moyenne", 1.5),
    ("is_night", "Achat en ligne de nuit", 1.0),
    ("new_country", "Pays jamais vu", 1.0),
]


def triggered(row: Mapping[str, float]) -> list[tuple[str, float]]:
    checks = {
        "small_count_1h": row["small_count_1h"] >= 3,
        "speed_kmh": row["speed_kmh"] > 900 and not row["is_online"],
        "new_device": bool(row["new_device"] and row["high_risk_category"]),
        "amount_to_average": row["amount_to_average"] > 5,
        "is_night": bool(row["is_night"] and row["is_online"]),
        "new_country": bool(row["new_country"]),
    }
    return [(label, points) for name, label, points in RULES if checks[name]]


def score(row: Mapping[str, float]) -> float:
    points = sum(p for _, p in triggered(row))
    # A tiny amount term breaks ties so that ranking under an alert budget is deterministic.
    return points + min(row["amount"], 10_000.0) / 1e6
