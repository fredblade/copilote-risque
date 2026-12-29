"""Runtime settings, read from environment variables prefixed with COPILOTE_."""

from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="COPILOTE_", env_file=".env", extra="ignore")

    data_dir: Path = Path("var")
    # Two keys, two roles: the payment system may only score; only analysts read and decide.
    scoring_key: SecretStr = SecretStr("")
    analyst_key: SecretStr = SecretStr("")

    llm: Literal["auto", "fake", "anthropic"] = "auto"
    model_id: str = "claude-opus-5-6"
    effort: Literal["low", "medium", "high"] = "medium"
    prompt_version: str = "v2"

    @property
    def analytics_db(self) -> Path:
        return self.data_dir / "data.db"

    @property
    def labels_db(self) -> Path:
        # Kept apart from the analytics database so the agent can never read ground truth.
        return self.data_dir / "labels.db"

    @property
    def app_db(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def bundle_path(self) -> Path:
        return self.data_dir / "model.joblib"
