"""Request and response bodies. Unknown fields are rejected."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

IDENTIFIER = r"^[A-Za-z0-9][A-Za-z0-9-]{0,39}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TransactionIn(Strict):
    transaction_id: str = Field(pattern=IDENTIFIER)
    customer_id: str = Field(pattern=IDENTIFIER)
    merchant_id: str = Field(pattern=IDENTIFIER)
    occurred_at: datetime
    amount: float = Field(gt=0, le=1_000_000, allow_inf_nan=False)
    channel: Literal["en_personne", "en_ligne"]
    device_id: str = Field(pattern=r"^[A-Za-z0-9-]{1,40}$")
    country: str = Field(pattern=r"^[A-Z]{2}$")
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    memo: str = Field(default="", max_length=200)


class ScoreOut(Strict):
    transaction_id: str
    probability: float
    threshold: float
    alert: bool
    model_version: str


class DecisionIn(Strict):
    decision: Literal["fraude_confirmee", "legitime", "information_demandee"]
    justification: str = Field(min_length=10, max_length=1000)
    analyst: str = Field(min_length=2, max_length=60)
