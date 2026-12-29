"""Detect whether a Claude credential is available, without ever reading its value."""

import os
from collections.abc import Mapping

VARIABLES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE")


def has_credentials(environment: Mapping[str, str] = os.environ) -> bool:
    return any(environment.get(name) for name in VARIABLES)
