"""Fill the analyst queue by scoring the most recent days of the dataset."""

from datetime import timedelta

import numpy as np

from copilote.config import Settings
from copilote.data.store import Repository
from copilote.domain import format_time, parse_time
from copilote.modeling.evaluate import budget_mask
from copilote.modeling.features import build_matrix
from copilote.modeling.model import Bundle, to_matrix
from copilote.service.appstore import AppStore


def fill_alert_queue(settings: Settings, days: int = 7, per_day: int = 20) -> int:
    repository = Repository(settings.analytics_db)
    customers, merchants, transactions = repository.everything()
    bundle = Bundle.load(settings.bundle_path)
    rows = build_matrix(customers, merchants, transactions)
    start = format_time(parse_time(transactions[-1].occurred_at) - timedelta(days=days))
    recent = [i for i, tx in enumerate(transactions) if tx.occurred_at >= start]
    probabilities = bundle.probabilities(to_matrix([rows[i] for i in recent]))
    dates = np.array([transactions[i].occurred_at[:10] for i in recent])
    selected = np.flatnonzero(budget_mask(probabilities, dates, per_day))
    store = AppStore(settings.app_db)
    store.add_alerts(
        (tx.transaction_id, tx.customer_id, tx.occurred_at, tx.amount, float(probabilities[i]))
        for i in selected
        for tx in [transactions[recent[i]]]
    )
    return len(selected)
