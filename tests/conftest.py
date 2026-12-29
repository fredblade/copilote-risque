import pytest

from copilote.config import Settings
from copilote.data.generator import Dataset, generate
from copilote.data.store import save
from copilote.modeling.train import train


@pytest.fixture(scope="session")
def small_dataset() -> Dataset:
    return generate(seed=7, n_customers=200, n_merchants=120, days=60, episodes_per_day=30)


@pytest.fixture(scope="session")
def trained(small_dataset: Dataset, tmp_path_factory: pytest.TempPathFactory) -> Settings:
    """A small dataset saved to disk and a model trained on it, shared by the slower tests."""
    directory = tmp_path_factory.mktemp("var")
    settings = Settings(
        data_dir=directory, scoring_key="score-test", analyst_key="analyst-test", llm="fake"
    )
    save(small_dataset, settings.analytics_db, settings.labels_db)
    train(small_dataset, settings.bundle_path, directory / "reports", alerts_per_day=30)
    return settings
