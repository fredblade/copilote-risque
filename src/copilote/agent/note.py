"""The investigation note: its schema and the checks applied to what the model writes."""

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Recommendation = Literal["escalader", "demander_information", "classer_legitime"]


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statement: str = Field(min_length=5, max_length=600)
    sources: list[str] = Field(min_length=1)


class Note(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=10, max_length=900)
    findings: list[Finding] = Field(min_length=1, max_length=10)
    policy_references: list[str]
    recommendation: Recommendation
    confidence: Literal["faible", "moyenne", "elevee"]
    open_questions: list[str]
    suspicious_content: bool


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


_STRING = {"type": "string"}
_STRINGS = {"type": "array", "items": _STRING}

# Hand-written because strict tool schemas do not accept length constraints.
NOTE_SCHEMA = _object(
    {
        "summary": {"type": "string", "description": "Résumé en 2 ou 3 phrases."},
        "findings": {
            "type": "array",
            "items": _object(
                {
                    "statement": _STRING,
                    "sources": {**_STRINGS, "description": "Identifiants source_id, ex. S1."},
                }
            ),
        },
        "policy_references": {**_STRINGS, "description": "Sections lues, ex. 'POL-02 §1'."},
        "recommendation": {
            "type": "string",
            "enum": ["escalader", "demander_information", "classer_legitime"],
        },
        "confidence": {"type": "string", "enum": ["faible", "moyenne", "elevee"]},
        "open_questions": _STRINGS,
        "suspicious_content": {"type": "boolean"},
    }
)


class InvalidNote(Exception):
    pass


_NUMBER = re.compile(r"(?<![\w§-])\d+(?:[  ]\d{3})*(?:[.,]\d+)?")


def numbers_in(text: str) -> set[float]:
    found = set()
    for match in _NUMBER.findall(text):
        found.add(float(match.replace(" ", "").replace(" ", "").replace(",", ".")))
    return found


def check_citations(note: Note, sources: dict[str, str], sections_read: set[str]) -> None:
    """Reject citations of results or policy sections the model never received."""
    problems = []
    for finding in note.findings:
        unknown = [s for s in finding.sources if s not in sources]
        if unknown:
            problems.append(f"sources inexistantes : {', '.join(unknown)}")
    unread = [p for p in note.policy_references if p not in sections_read]
    if unread:
        problems.append(f"sections de politique non consultées : {', '.join(unread)}")
    if problems:
        raise InvalidNote(" ; ".join(problems))


def unverified_numbers(note: Note, sources: dict[str, str]) -> list[str]:
    """Figures stated in a finding that do not appear in the results it cites.

    A heuristic shown to the analyst as a warning, not a proof of correctness.
    """
    warnings = []
    for finding in note.findings:
        cited = " ".join(sources.get(s, "") for s in finding.sources)
        available = numbers_in(cited.replace(",", " , "))
        for number in numbers_in(finding.statement):
            if not any(abs(number - a) <= max(0.5, 0.005 * abs(a)) for a in available):
                warnings.append(f"{number:g} dans « {finding.statement} »")
    return warnings
