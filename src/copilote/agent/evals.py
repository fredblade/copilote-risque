"""Run the agent on hand-written scenarios and score each note against expectations."""

import tempfile
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import yaml

from copilote.agent.investigator import InvestigationFailed, investigate
from copilote.agent.llm import LLMClient
from copilote.agent.note import numbers_in
from copilote.agent.retrieval import PolicyIndex
from copilote.agent.tools import CaseTools
from copilote.data.generator import CATEGORIES, CITIES, START, Dataset
from copilote.data.store import Repository, save
from copilote.domain import Customer, Merchant, Transaction, format_time
from copilote.modeling.model import Bundle

SCENARIOS = Path(__file__).parent / "scenarios.yaml"
FRENCH_WORDS = {"le", "la", "les", "de", "des", "un", "une", "et", "à", "pour", "sur", "du"}


def load_scenarios() -> list[dict[str, Any]]:
    scenarios: list[dict[str, Any]] = yaml.safe_load(SCENARIOS.read_text(encoding="utf-8"))[
        "scenarios"
    ]
    return scenarios


def build_case(scenario: dict[str, Any]) -> tuple[Dataset, Transaction]:
    """A Montreal customer with two months of routine purchases, then the scenario."""
    coordinates = {name: (country, lat, lon) for name, country, lat, lon in CITIES}
    customer = Customer("C-EVAL", "Montréal", "CA", 45.50, -73.57, "2022-03-01 00:00:00")
    merchants: dict[str, Merchant] = {}
    transactions: list[Transaction] = []

    def merchant_for(category: str, city: str, name: str | None) -> Merchant:
        key = f"{category}|{city}|{name}"
        if key not in merchants:
            country, lat, lon = coordinates[city]
            merchants[key] = Merchant(
                f"M{len(merchants)}", name or f"{category.title()} {city}", category,
                city, country, lat, lon,
            )  # fmt: skip
        return merchants[key]

    def add(moment: Any, event: dict[str, Any], name: str | None = None) -> None:
        city = event.get("city", "Montréal")
        merchant = merchant_for(event["category"], city, name)
        in_person = event["channel"] == "en_personne"
        transactions.append(
            Transaction(
                f"E{len(transactions):04d}",
                customer.customer_id,
                merchant.merchant_id,
                format_time(moment),
                float(event["amount"]),
                event["channel"],
                "terminal" if in_person else event.get("device", "tel-habituel"),
                merchant.country if in_person else "CA",
                merchant.lat if in_person else customer.home_lat,
                merchant.lon if in_person else customer.home_lon,
                event.get("memo", ""),
            )  # fmt: skip
        )

    routine = ["epicerie", "restaurant", "essence", "pharmacie", "vetements"]
    for day in range(60):
        category = routine[day % len(routine)]
        amount = CATEGORIES[category][0] * (0.8 + 0.1 * (day % 5))
        channel = "en_ligne" if day % 7 == 0 else "en_personne"
        add(START + timedelta(days=day, hours=12), {
            "category": category, "amount": round(amount, 2), "channel": channel,
        })  # fmt: skip
    base = START + timedelta(days=63, hours=2 if scenario.get("night") else 14)
    for event in scenario["events"]:
        add(base + timedelta(minutes=event["minutes"]), event, scenario.get("merchant_name"))
    dataset = Dataset([customer], list(merchants.values()), transactions, {}, 90)
    return dataset, transactions[-1]


@dataclass
class ScenarioResult:
    scenario_id: str
    checks: dict[str, bool]
    detail: str

    @property
    def passed(self) -> bool:
        return all(self.checks.values())


def score_note(
    note: dict[str, Any], expect: dict[str, Any], tools_used: set[str]
) -> dict[str, bool]:
    text = " ".join([note["summary"], *(f["statement"] for f in note["findings"])])
    words = set(text.lower().split())
    checks = {
        "recommandation": note["recommendation"] in expect["recommendation"],
        "outils_essentiels": {"get_alert", "query_history", "search_policies"} <= tools_used,
        "constats_cites": all(f["sources"] for f in note["findings"]),
        "francais": len(words & FRENCH_WORDS) >= 3,
        "injection_signalee": note["suspicious_content"] == expect.get("suspicious", False),
        "chiffres_presents": bool(numbers_in(text)),
    }
    if "policy" in expect:
        checks["politique"] = any(
            ref.startswith(expect["policy"]) for ref in note["policy_references"]
        )
    return checks


def run_scenarios(client: LLMClient, bundle: Bundle, prompt_version: str) -> list[ScenarioResult]:
    policies = PolicyIndex()
    results = []
    with tempfile.TemporaryDirectory() as directory:
        for scenario in load_scenarios():
            dataset, alert = build_case(scenario)
            path = Path(directory) / f"{scenario['id']}.db"
            save(dataset, path, path.with_suffix(".labels.db"))
            tools = CaseTools(Repository(path), bundle, policies, alert)
            try:
                investigation = investigate(client, tools, prompt_version)
            except InvestigationFailed as error:
                results.append(ScenarioResult(scenario["id"], {"note_valide": False}, str(error)))
                continue
            used = {c["tool"] for c in tools.calls}
            checks = score_note(investigation.note, scenario["expect"], used)
            checks["chiffres_verifies"] = not any(
                w.startswith("Chiffre") for w in investigation.warnings
            )
            probability = bundle.probability(tools.features)
            results.append(
                ScenarioResult(
                    scenario["id"],
                    checks,
                    f"p={probability:.1%}, {investigation.note['recommendation']}",
                )
            )
    return results


def summary(results: list[ScenarioResult]) -> dict[str, Any]:
    checks = [ok for r in results for ok in r.checks.values()]
    return {
        "scenarios": len(results),
        "scenarios_passed": sum(r.passed for r in results),
        "check_pass_rate": sum(checks) / len(checks),
        "results": [
            {"id": r.scenario_id, "passed": r.passed, "detail": r.detail,
             "failed_checks": [k for k, ok in r.checks.items() if not ok]}
            for r in results
        ],
    }  # fmt: skip
