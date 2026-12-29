import pytest

from copilote.data.generator import Dataset, generate


@pytest.fixture(scope="session")
def small_dataset() -> Dataset:
    return generate(seed=7, n_customers=200, n_merchants=120, days=60, episodes_per_day=30)
