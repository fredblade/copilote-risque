"""Plain records shared by data generation, training, serving and the agent."""

from dataclasses import dataclass
from datetime import datetime

TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

HIGH_RISK_CATEGORIES = frozenset({"electronique", "cartes_cadeaux", "crypto", "bijouterie"})


def format_time(moment: datetime) -> str:
    return moment.strftime(TIME_FORMAT)


def parse_time(text: str) -> datetime:
    return datetime.strptime(text, TIME_FORMAT)


@dataclass(frozen=True)
class Customer:
    customer_id: str
    home_city: str
    home_country: str
    home_lat: float
    home_lon: float
    account_opened: str


@dataclass(frozen=True)
class Merchant:
    merchant_id: str
    name: str
    category: str
    city: str
    country: str
    lat: float
    lon: float


@dataclass(frozen=True)
class Transaction:
    transaction_id: str
    customer_id: str
    merchant_id: str
    occurred_at: str
    amount: float
    channel: str  # "en_personne" | "en_ligne"
    device_id: str
    country: str
    lat: float
    lon: float
    memo: str  # free text supplied by the merchant: untrusted, never a model feature
