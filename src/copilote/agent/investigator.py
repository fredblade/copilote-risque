"""The agent loop: call the model, run its tools, validate the note it submits."""

import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from copilote.agent.llm import LLMClient
from copilote.agent.note import InvalidNote, Note, check_citations, unverified_numbers
from copilote.agent.tools import TOOLS, CaseTools

log = logging.getLogger(__name__)

PROMPT_DIR = Path(__file__).parent / "prompts"
MAX_TURNS = 10


class InvestigationFailed(Exception):
    """No valid note was produced; the alert simply stays with the analyst."""


@dataclass
class Investigation:
    alert_id: str
    note: dict[str, Any]
    sources: dict[str, str]
    tool_calls: list[dict[str, Any]]
    warnings: list[str]
    model: str
    simulated: bool
    prompt_version: str
    input_tokens: int
    output_tokens: int
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_prompt(version: str) -> str:
    if not version.isalnum():
        raise ValueError(f"invalid prompt version: {version!r}")
    return (PROMPT_DIR / version / "system.md").read_text(encoding="utf-8")


def investigate(
    client: LLMClient,
    tools: CaseTools,
    prompt_version: str,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),  # noqa: UP017
) -> Investigation:
    system = load_prompt(prompt_version)
    alert_id = tools.alert.transaction_id
    messages: list[dict[str, Any]] = [
        {"role": "user", "content": f"Enquête sur l'alerte {alert_id}."}
    ]
    input_tokens = output_tokens = 0
    note: Note | None = None

    for _ in range(MAX_TURNS):
        reply = client.create(system, messages, TOOLS)
        input_tokens += reply.input_tokens
        output_tokens += reply.output_tokens
        # Never run tool calls from a refused, truncated or malformed reply.
        if reply.stop_reason not in ("tool_use", "end_turn"):
            raise InvestigationFailed(f"réponse interrompue : {reply.stop_reason}")
        messages.append({"role": "assistant", "content": reply.content})
        if not reply.tool_calls:
            messages.append({"role": "user", "content": "Termine en appelant submit_note."})
            continue

        results = []
        for call in reply.tool_calls:
            if call.name == "submit_note":
                text, is_error = "Note reçue.", False
                try:
                    note = Note.model_validate(call.input)
                    check_citations(note, tools.sources, tools.sections_read)
                except (ValidationError, InvalidNote) as error:
                    note, text, is_error = None, f"Note refusée : {error}", True
                    tools.calls.append({"tool": call.name, "error": text})
            else:
                text, is_error = tools.run(call.name, call.input)
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": call.id,
                    "content": text,
                    "is_error": is_error,
                }
            )
        if note is not None:
            break
        messages.append({"role": "user", "content": results})

    if note is None:
        raise InvestigationFailed("aucune note valide après le nombre maximal d'échanges")

    warnings = [f"Chiffre non retrouvé dans les sources : {w}" for w in
                unverified_numbers(note, tools.sources)]  # fmt: skip
    if tools.sandbox.suspicious:
        # Set by code, not left to the model's judgement.
        note.suspicious_content = True
        warnings.append(
            "Instruction suspecte détectée et retirée dans les données : "
            + ", ".join(sorted(set(tools.sandbox.suspicious)))
        )
    log.info("investigation alert=%s model=%s turns=%d", alert_id, client.model_name,
             len(messages) // 2)  # fmt: skip
    return Investigation(
        alert_id=alert_id,
        note=note.model_dump(),
        sources=tools.sources,
        tool_calls=tools.calls,
        warnings=warnings,
        model=client.model_name,
        simulated=client.is_fake,
        prompt_version=prompt_version,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        created_at=now().isoformat(timespec="seconds"),
    )
