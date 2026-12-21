"""A scripted HTTP transport: replays one recorded reply and remembers what was sent."""

from collections.abc import Mapping
from dataclasses import dataclass

from agentos.core.jsonvalue import JsonObject
from agentos.models.http import HttpResponse, TransportError


@dataclass(frozen=True)
class Sent:
    """One request as it left the adapter."""

    url: str
    headers: Mapping[str, str]
    body: JsonObject


class FixtureTransport:
    """An `HttpTransport` that answers with a fixed status and body, or fails like a network."""

    def __init__(self, status: int = 200, reply: str = "", fails: bool = False) -> None:
        self._response = HttpResponse(status, reply)
        self._fails = fails
        self.sent: list[Sent] = []

    async def post_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> HttpResponse:
        self.sent.append(Sent(url, dict(headers), body))
        if self._fails:
            raise TransportError("no route to the server")
        return self._response
