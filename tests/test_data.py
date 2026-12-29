from copilote.data.generator import Dataset, generate
from copilote.data.store import Repository, save
from copilote.modeling.features import CustomerState, build_matrix


def test_generation_is_reproducible() -> None:
    first = generate(seed=3, n_customers=20, n_merchants=80, days=10)
    second = generate(seed=3, n_customers=20, n_merchants=80, days=10)
    assert first.transactions == second.transactions
    assert first.fraud == second.fraud


def test_fraud_is_rare_and_varied(small_dataset: Dataset) -> None:
    rate = len(small_dataset.fraud) / len(small_dataset.transactions)
    assert 0.001 < rate < 0.08
    assert len(set(small_dataset.fraud.values())) == 4


def test_features_do_not_see_the_future(small_dataset: Dataset) -> None:
    half = small_dataset.transactions[: len(small_dataset.transactions) // 2]
    full = build_matrix(
        small_dataset.customers, small_dataset.merchants, small_dataset.transactions
    )
    truncated = build_matrix(small_dataset.customers, small_dataset.merchants, half)
    assert truncated == full[: len(half)]


def test_serving_features_match_training(small_dataset: Dataset, tmp_path) -> None:  # type: ignore[no-untyped-def]
    save(small_dataset, tmp_path / "data.db", tmp_path / "labels.db")
    repository = Repository(tmp_path / "data.db")
    matrix = build_matrix(
        small_dataset.customers, small_dataset.merchants, small_dataset.transactions
    )
    index = len(small_dataset.transactions) - 1
    tx = small_dataset.transactions[index]
    customer = repository.customer(tx.customer_id)
    merchant = repository.merchant(tx.merchant_id)
    assert customer and merchant
    state = CustomerState.from_transactions(repository.history(tx.customer_id, tx.occurred_at))
    assert state.features(tx, customer, merchant) == matrix[index]
