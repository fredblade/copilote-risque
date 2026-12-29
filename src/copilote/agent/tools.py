"""The agent's tools. All are read-only; every result gets a citable source identifier."""

import json
from dataclasses import asdict, dataclass, field
from typing import Any

from copilote.agent.note import NOTE_SCHEMA
from copilote.agent.retrieval import PolicyIndex
from copilote.agent.sandbox import SCHEMA, QueryRejected, Sandbox, build_sandbox
from copilote.data.store import Repository
from copilote.domain import Transaction
from copilote.modeling import rules
from copilote.modeling.features import CustomerState
from copilote.modeling.model import Bundle


def _tool(name: str, description: str, properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


TOOLS: list[dict[str, Any]] = [
    _tool("get_alert", "Transaction en alerte, probabilité du modèle, seuil et règles.", {}),
    _tool("explain_score", "Contributions SHAP des variables au score de l'alerte.", {}),
    _tool(
        "query_history",
        "Requête SELECT (SQLite) sur l'historique du client de l'alerte, jusqu'à l'alerte. "
        f"50 lignes au maximum. Tables :\n{SCHEMA}",
        {"sql": {"type": "string"}},
    ),
    _tool(
        "search_policies",
        "Recherche dans les politiques internes de traitement de la fraude.",
        {"query": {"type": "string"}},
    ),
    {
        "name": "submit_note",
        "description": "Remet la note d'enquête à l'analyste. À appeler une fois, à la fin.",
        "strict": True,
        "input_schema": NOTE_SCHEMA,
    },
]


@dataclass
class CaseTools:
    """Tool implementations bound to one alert."""

    repository: Repository
    bundle: Bundle
    policies: PolicyIndex
    alert: Transaction
    sources: dict[str, str] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)
    sections_read: set[str] = field(default_factory=set)
    sandbox: Sandbox = field(init=False)

    def __post_init__(self) -> None:
        self.sandbox = build_sandbox(self.repository, self.alert)
        customer = self.repository.customer(self.alert.customer_id)
        merchant = self.repository.merchant(self.alert.merchant_id)
        if customer is None or merchant is None:
            raise ValueError("alert refers to an unknown customer or merchant")
        history = self.repository.history(self.alert.customer_id, self.alert.occurred_at)
        state = CustomerState.from_transactions(history)
        self.features = state.features(self.alert, customer, merchant)

    def run(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """Execute a tool. Returns the text for the model and whether it is an error."""
        try:
            data = self._dispatch(name, arguments)
        except (QueryRejected, KeyError, TypeError) as error:
            self.calls.append({"tool": name, "input": arguments, "error": str(error)})
            return str(error), True
        source_id = f"S{len(self.sources) + 1}"
        text = json.dumps({"source_id": source_id, "data": data}, ensure_ascii=False)
        self.sources[source_id] = text
        self.calls.append({"tool": name, "input": arguments, "source_id": source_id})
        return text, False

    def _dispatch(self, name: str, arguments: dict[str, Any]) -> Any:
        if name == "get_alert":
            return self._alert()
        if name == "explain_score":
            return self.bundle.explain(self.features, top=6)
        if name == "query_history":
            return self.sandbox.query(arguments["sql"])
        if name == "search_policies":
            found = self.policies.search(arguments["query"])
            self.sections_read.update(s.section_id for s in found)
            return [asdict(s) for s in found]
        raise KeyError(f"outil inconnu : {name}")

    def _alert(self) -> dict[str, Any]:
        identifier = self.alert.transaction_id
        if not identifier.replace("-", "").isalnum():
            raise QueryRejected("identifiant de transaction invalide")
        found = self.sandbox.query(
            "SELECT t.*, m.name AS merchant_name, m.category AS merchant_category "
            "FROM transactions t JOIN merchants m USING (merchant_id) "
            f"WHERE t.transaction_id = '{identifier}'"
        )
        probability = self.bundle.probability(self.features)
        return {
            "transaction": dict(zip(found["columns"], found["rows"][0], strict=True)),
            "probability_percent": round(100 * probability, 2),
            "threshold_percent": round(100 * self.bundle.threshold, 2),
            "rules": [label for label, _ in rules.triggered(self.features)],
            "features": {k: round(v, 2) for k, v in self.features.items()},
        }
