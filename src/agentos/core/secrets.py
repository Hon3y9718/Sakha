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
        self._spellings = {form for secret in secrets for form in _spellings(secret.reveal())}
        self._compile()

    def _compile(self) -> None:
        # Longest first, so the longest secret wins where one contains another.
        longest_first = sorted(self._spellings, key=len, reverse=True)
        self._pattern = (
            re.compile("|".join(map(re.escape, longest_first))) if self._spellings else None
        )
        self._hold = len(longest_first[0]) - 1 if self._spellings else 0

    def add(self, secret: Secret) -> None:
        """Hides this secret from now on, wherever this redactor is shared."""
        self._spellings |= set(_spellings(secret.reveal()))
        self._compile()

    @property
    def hold(self) -> int:
        """One less than the longest way any secret can be written; 0 with no secrets."""
        return self._hold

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


class StreamRedactor:
    """Redacts text that arrives in pieces, so a secret cut between two pieces is never shown.

    It keeps back the end of what it has seen (at most `hold` characters), because that end may be
    the start of a secret. Call `finish` when the text is complete; if it never is (the call was
    cancelled or failed) the kept-back end is simply never given out.
    """

    def __init__(self, redactor: Redactor) -> None:
        self._redactor = redactor
        self._kept = ""

    def feed(self, piece: str) -> str:
        """Adds a piece; returns the text that is now safe to show."""
        text = self._redactor.redact(self._kept + piece)
        cut = max(len(text) - self._redactor.hold, 0)
        self._kept = text[cut:]
        return text[:cut]

    def finish(self) -> str:
        """Returns what was being kept back, redacted. The text is complete."""
        text = self._redactor.redact(self._kept)
        self._kept = ""
        return text


def _spellings(value: str) -> set[str]:
    return {
        value,
        json.dumps(value)[1:-1],
        json.dumps(value, ensure_ascii=False)[1:-1],
        urllib.parse.quote(value, safe=""),
        urllib.parse.quote_plus(value),
    }
