"""Point-in-time features.

The same code builds the training matrix and scores live transactions, so there is no
training/serving skew. A feature only sees what happened before the transaction.
"""

import math
from collections import deque
from collections.abc import Iterable

from copilote.domain import (
    HIGH_RISK_CATEGORIES,
    Customer,
    Merchant,
    Transaction,
    parse_time,
)

FEATURES: dict[str, str] = {
    "amount": "Montant ($)",
    "amount_to_average": "Montant / moyenne du client",
    "hour": "Heure de la journée",
    "is_night": "Transaction de nuit (0 h à 5 h)",
    "is_online": "Achat en ligne",
    "high_risk_category": "Catégorie de marchand à risque",
    "new_device": "Appareil jamais vu",
    "new_country": "Pays jamais vu",
    "new_merchant": "Marchand jamais vu",
    "abroad": "Hors du pays du client",
    "distance_from_home_km": "Distance du domicile (km)",
    "speed_kmh": "Vitesse implicite depuis la dernière transaction (km/h)",
    "minutes_since_previous": "Minutes depuis la dernière transaction",
    "count_1h": "Transactions dans la dernière heure",
    "count_24h": "Transactions dans les 24 dernières heures",
    "amount_24h": "Total dépensé sur 24 h ($)",
    "small_count_1h": "Petits montants (< 5 $) dans la dernière heure",
    "account_age_days": "Ancienneté du compte (jours)",
}


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance (haversine)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2
    a += math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


class CustomerState:
    """Running summary of one customer's past transactions."""

    def __init__(self, history: Iterable[tuple[Transaction, float]] = ()) -> None:
        self.count = 0
        self.total = 0.0
        self.devices: set[str] = set()
        self.countries: set[str] = set()
        self.merchants: set[str] = set()
        self.recent: deque[tuple[float, float]] = deque()  # (epoch seconds, amount), last 24 h
        self.last: tuple[float, float, float] | None = None  # (epoch seconds, lat, lon)
        for tx, seconds in history:
            self.update(tx, seconds)

    @classmethod
    def from_transactions(cls, history: Iterable[Transaction]) -> "CustomerState":
        return cls((tx, epoch_seconds(tx)) for tx in history)

    def update(self, tx: Transaction, seconds: float) -> None:
        self.count += 1
        self.total += tx.amount
        self.devices.add(tx.device_id)
        self.countries.add(tx.country)
        self.merchants.add(tx.merchant_id)
        self.recent.append((seconds, tx.amount))
        self.last = (seconds, tx.lat, tx.lon)

    def features(self, tx: Transaction, customer: Customer, merchant: Merchant) -> dict[str, float]:
        now = epoch_seconds(tx)
        while self.recent and self.recent[0][0] < now - 86_400:
            self.recent.popleft()
        last_hour = [amount for seconds, amount in self.recent if seconds >= now - 3600]
        moment = parse_time(tx.occurred_at)
        if self.last is None:
            minutes, speed = 7 * 24 * 60.0, 0.0
        else:
            seconds, lat, lon = self.last
            minutes = min((now - seconds) / 60, 7 * 24 * 60.0)
            hours = max(now - seconds, 60) / 3600
            speed = min(distance_km(lat, lon, tx.lat, tx.lon) / hours, 20_000.0)
        average = self.total / self.count if self.count else tx.amount
        known = self.count > 0
        return {
            "amount": tx.amount,
            "amount_to_average": tx.amount / max(average, 1.0),
            "hour": float(moment.hour),
            "is_night": float(moment.hour < 5),
            "is_online": float(tx.channel == "en_ligne"),
            "high_risk_category": float(merchant.category in HIGH_RISK_CATEGORIES),
            "new_device": float(known and tx.device_id not in self.devices),
            "new_country": float(known and tx.country not in self.countries),
            "new_merchant": float(known and tx.merchant_id not in self.merchants),
            "abroad": float(tx.country != customer.home_country),
            "distance_from_home_km": distance_km(
                customer.home_lat, customer.home_lon, tx.lat, tx.lon
            ),
            "speed_kmh": speed,
            "minutes_since_previous": minutes,
            "count_1h": float(len(last_hour)),
            "count_24h": float(len(self.recent)),
            "amount_24h": sum(amount for _, amount in self.recent),
            "small_count_1h": float(sum(1 for amount in last_hour if amount < 5)),
            "account_age_days": (moment - parse_time(customer.account_opened)).total_seconds()
            / 86_400,
        }


def features_at(history: Iterable[Transaction], tx: Transaction, customer: Customer,
                merchant: Merchant) -> dict[str, float]:  # fmt: skip
    """Features of one live transaction given the customer's earlier ones."""
    return CustomerState.from_transactions(history).features(tx, customer, merchant)


def epoch_seconds(tx: Transaction) -> float:
    return parse_time(tx.occurred_at).timestamp()


def build_matrix(
    customers: Iterable[Customer],
    merchants: Iterable[Merchant],
    transactions: Iterable[Transaction],
) -> list[dict[str, float]]:
    """One feature row per transaction; `transactions` must be sorted by time."""
    by_customer = {c.customer_id: c for c in customers}
    by_merchant = {m.merchant_id: m for m in merchants}
    states: dict[str, CustomerState] = {}
    rows = []
    for tx in transactions:
        state = states.setdefault(tx.customer_id, CustomerState())
        rows.append(state.features(tx, by_customer[tx.customer_id], by_merchant[tx.merchant_id]))
        state.update(tx, epoch_seconds(tx))
    return rows
