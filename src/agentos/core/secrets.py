"""Secrets that cannot leak by accident, and the filter that removes them from text."""

from __future__ import annotations

import json
import re
import urllib.parse
from collections.abc import Iterable
from typing import Protocol

from agentos.core.jsonvalue import JsonValue

REDACTED = "[REDACTED]"
MIN_SECRET_LENGTH = 8


class SecretError(ValueError):
    """A value that cannot be used as a secret. Messages never contain the value."""


class SecretNotFoundError(SecretError):
    """No source has the secret. The message names it and says how to add it, never a value."""


class SecretStore(Protocol):
    """Where API keys come from."""

    def get(self, name: str) -> Secret:
        """The secret called `name`; raises `SecretNotFoundError` if no source has it."""
        ...


class Secret:
    """An API key or token. Printing, logging or formatting it shows `[REDACTED]`."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        if len(value) < MIN_SECRET_LENGTH:
            raise SecretError(f"a secret needs at least {MIN_SECRET_LENGTH} characters")
        if value != value.strip():
            raise SecretError("a secret must not start or end with whitespace")
        if not value.isprintable():
            raise SecretError("a secret must only have printable characters (non-printable found)")
        self._value = value

    def reveal(self) -> str:
        """The secret value. Call this only where the value must be sent (a request header)."""
        return self._value

    def __repr__(self) -> str:
        return f"Secret({REDACTED})"


class Redactor:
    """Replaces known secret values, and their JSON and URL spellings, with `[REDACTED]`."""

    def __init__(self, secrets: Iterable[Secret]) -> None:
        spellings = {form for secret in secrets for form in _spellings(secret.reveal())}
        # Longest first, so the longest secret wins where one contains another.
        longest_first = sorted(spellings, key=len, reverse=True)
        self._pattern = re.compile("|".join(map(re.escape, longest_first))) if spellings else None

    def redact(self, text: str) -> str:
        """`text` with every secret replaced by `[REDACTED]`."""
        return self._pattern.sub(REDACTED, text) if self._pattern else text

    def redact_json(self, value: JsonValue) -> JsonValue:
        """A copy of a JSON structure with secrets removed from every string and dict key."""
        if isinstance(value, str):
            return self.redact(value)
        if isinstance(value, list):
            return [self.redact_json(item) for item in value]
        if isinstance(value, dict):
            return {self.redact(key): self.redact_json(item) for key, item in value.items()}
        return value


def _spellings(value: str) -> set[str]:
    return {
        value,
        json.dumps(value)[1:-1],
        json.dumps(value, ensure_ascii=False)[1:-1],
        urllib.parse.quote(value, safe=""),
        urllib.parse.quote_plus(value),
    }
