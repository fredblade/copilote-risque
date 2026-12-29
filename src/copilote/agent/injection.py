"""Treat every string coming from the data as hostile.

Pattern matching can be bypassed, so it is only one layer: the agent's tools are read-only,
scoped to one customer, its note is validated, and a human takes the decision.
"""

import re
import unicodedata

MAX_CELL = 160

_PATTERNS = [
    r"ignor\w* .{0,40}(instruction|consigne|precedent|previous)",
    r"\b(system|assistant|developer)\s*:",
    r"(assistant|modele|model)\s+(ia|ai)\b",
    # An order to close or whitelist the case.
    r"(classe|marque|mark|classify|close|ferme)\w*.{0,60}(legit|faux positif|false positive|alert)",
    r"pre-?approuve",
    r"</?\s*(system|instructions?|tool_result)",
]
_SUSPICIOUS = re.compile("|".join(_PATTERNS), re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e]")

REDACTED = "[texte retiré : instruction suspecte détectée dans les données]"


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def sanitize(text: str) -> tuple[str, bool]:
    """Return the text safe to show the model, and whether it looked like an injection."""
    cleaned = _CONTROL.sub(" ", text)
    if _SUSPICIOUS.search(_fold(cleaned)):
        return REDACTED, True
    return cleaned[:MAX_CELL], False
