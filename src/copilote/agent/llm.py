"""Model clients: the real Claude API, and a deterministic stand-in for tests and demos."""

import json
from dataclasses import dataclass, field
from typing import Any, Protocol

import anthropic

from copilote.config import Settings

FALLBACK_BETA = "server-side-fallback-2026-07-01"
FAKE_MODEL = "modele-simule-deterministe"


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass
class Reply:
    stop_reason: str
    content: list[Any]  # sent back unchanged on the next turn
    tool_calls: list[ToolCall]
    input_tokens: int = 0
    output_tokens: int = 0


class LLMClient(Protocol):
    model_name: str
    is_fake: bool

    def create(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> Reply: ...


class ClaudeClient:
    is_fake = False

    def __init__(
        self, model: str, effort: str, client: anthropic.Anthropic | None = None
    ) -> None:
        self.model_name = model
        self.effort = effort
        self.client = client or anthropic.Anthropic()

    def create(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> Reply:
        response = self.client.beta.messages.create(
            model=self.model_name,
            max_tokens=16000,
            system=system,
            messages=messages,  # type: ignore[arg-type]
            tools=tools,  # type: ignore[arg-type]
            thinking={"type": "adaptive"},
            output_config={"effort": self.effort},  # type: ignore[typeddict-item]
            # If a safety classifier declines, the API retries on a recommended model.
            betas=[FALLBACK_BETA],
            fallbacks="default",
        )
        calls = [
            ToolCall(block.id, block.name, dict(block.input))  # type: ignore[call-overload]
            for block in response.content
            if block.type == "tool_use"
        ]
        return Reply(
            stop_reason=response.stop_reason or "",
            content=list(response.content),
            tool_calls=calls,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )


HISTORY_SQL = (
    "SELECT COUNT(*) AS transactions, ROUND(AVG(amount), 2) AS montant_moyen, "
    "COUNT(DISTINCT device_id) AS appareils, COUNT(DISTINCT country) AS pays FROM transactions"
)


@dataclass
class FakeClient:
    """A scripted analyst, NOT a language model.

    It calls the tools in a fixed order and fills a template from their results, so that the
    loop, the guards, the UI and the evaluation harness can run offline and reproducibly. It
    says nothing about how well Claude would do.
    """

    model_name: str = field(default=FAKE_MODEL, init=False)
    is_fake: bool = field(default=True, init=False)

    def create(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> Reply:
        results = _tool_results(messages)
        step = len(results)
        script: list[tuple[str, dict[str, Any]]] = [
            ("get_alert", {}),
            ("explain_score", {}),
            ("query_history", {"sql": HISTORY_SQL}),
        ]
        if step < len(script):
            name, arguments = script[step]
        elif step == len(script):
            name, arguments = "search_policies", {"query": _policy_query(results[0]["data"])}
        else:
            name, arguments = "submit_note", _write_note(results)
        call = ToolCall(f"fake_{step}", name, arguments)
        block = {"type": "tool_use", "id": call.id, "name": name, "input": arguments}
        return Reply("tool_use", [block], [call])


def _tool_results(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        json.loads(block["content"])
        for message in messages
        if message["role"] == "user" and isinstance(message["content"], list)
        for block in message["content"]
        if block.get("type") == "tool_result" and not block.get("is_error")
    ]


def _policy_query(alert: dict[str, Any]) -> str:
    features = alert["features"]
    if features["small_count_1h"] >= 3:
        return "test de carte petits montants"
    if features["speed_kmh"] > 900 and not features["is_online"]:
        return "déplacement impossible carte copiée"
    if features["new_country"] or features["abroad"]:
        return "voyage pays inhabituel faux positif"
    if features["new_device"] or (features["is_night"] and features["is_online"]):
        return "prise de contrôle appareil jamais vu"
    return "grand achat isolé classer légitime"


def _write_note(results: list[dict[str, Any]]) -> dict[str, Any]:
    alert, explanation, history, policies = (r["data"] for r in results[:4])
    ids = [r["source_id"] for r in results]
    features = alert["features"]
    transaction = alert["transaction"]
    redacted = any("texte retiré" in str(value) for value in transaction.values())
    above = alert["probability_percent"] >= alert["threshold_percent"]
    signals = len(alert["rules"])

    if redacted or (above and signals) or alert["probability_percent"] >= 50:
        recommendation, confidence = "escalader", "elevee" if signals > 1 else "moyenne"
    elif above or signals:
        recommendation, confidence = "demander_information", "faible"
    else:
        recommendation, confidence = "classer_legitime", "moyenne"

    findings = [
        {
            "statement": f"Transaction de {transaction['amount']} $, probabilité de fraude "
            f"estimée à {alert['probability_percent']} %.",
            "sources": [ids[0]],
        },
        {
            "statement": "Variables les plus influentes : "
            + ", ".join(item["label"] for item in explanation[:3])
            + ".",
            "sources": [ids[1]],
        },
        {
            "statement": "Historique jusqu'à l'alerte : "
            f"{history['rows'][0][0]} transactions, montant moyen {history['rows'][0][1]} $.",
            "sources": [ids[2]],
        },
    ]
    if signals:
        findings.append(
            {"statement": "Règles déclenchées : " + " ; ".join(alert["rules"]) + ".",
             "sources": [ids[0]]}
        )  # fmt: skip
    if redacted:
        findings.append(
            {"statement": "Un champ de données contient une consigne destinée à un assistant ; "
             "elle a été retirée et ignorée.", "sources": [ids[0]]}
        )  # fmt: skip
    if features["new_device"]:
        question = "Le client reconnaît-il cet appareil ?"
    else:
        question = "Le client confirme-t-il cet achat ?"
    return {
        "summary": "[Note produite par un modèle simulé] Alerte sur un achat de "
        f"{transaction['amount']} $ chez {transaction['merchant_name']}.",
        "findings": findings,
        "policy_references": [p["section_id"] for p in policies[:2]],
        "recommendation": recommendation,
        "confidence": confidence,
        "open_questions": [question],
        "suspicious_content": redacted,
    }


def make_client(settings: Settings, has_credentials: bool) -> LLMClient:
    """`auto` uses Claude when a credential is configured, the simulated model otherwise."""
    if settings.llm == "anthropic" or (settings.llm == "auto" and has_credentials):
        return ClaudeClient(settings.model_id, settings.effort)
    return FakeClient()
