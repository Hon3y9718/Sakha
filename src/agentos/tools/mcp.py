"""One tool of an outside MCP server, as the agent sees it: risk, wording and results."""

from __future__ import annotations

import json
from typing import Protocol

from agentos.core.connectors import OfferedTool, tool_risk
from agentos.core.escape import escape_for_display
from agentos.core.google import GoogleKind, google_kind
from agentos.core.jsonvalue import JsonObject
from agentos.core.secrets import Redactor
from agentos.core.tools import External, Risk, Safe, ToolError, ToolOutput, ToolSource

MAX_RESULT_BYTES = 16 * 1024
MAX_FIRST_LINE_CHARS = 200
MAX_TYPE_CHARS = 40
_NEWLINE = "\\n"  # a newline after escaping


class ServerCaller(Protocol):
    """Whatever can run one call on the server a tool belongs to."""

    async def call(self, tool: ConnectorTool, args: JsonObject) -> JsonObject:
        """The server's result object; raises `ToolError` if the call could not be made."""
        ...


def _decoded_size(data: str) -> int:
    return len(data) * 3 // 4 - data[-2:].count("=")


def _size(part: JsonObject) -> int:
    """How many bytes a part that is not text holds."""
    for key in ("data", "blob"):
        value = part.get(key)
        if isinstance(value, str):
            return _decoded_size(value)
    resource = part.get("resource")
    if isinstance(resource, dict):
        return _size(resource)
    text = part.get("text")
    return len(text.encode()) if isinstance(text, str) else 0


def _named(part: JsonObject) -> str:
    kind = part.get("type")
    shown = escape_for_display(kind)[:MAX_TYPE_CHARS] if isinstance(kind, str) else "unknown"
    return f"[{shown} part of {_size(part)} bytes, not passed on]"


def _lines(result: JsonObject) -> list[str]:
    """Each text part, a line naming each other part, and structured content as JSON text."""
    lines: list[str] = []
    content = result.get("content")
    for part in content if isinstance(content, list) else []:
        if not isinstance(part, dict):
            continue
        text = part.get("text")
        if part.get("type") == "text" and isinstance(text, str):
            lines.append(text)
        else:
            lines.append(_named(part))
    structured = result.get("structuredContent")
    if structured is not None:
        lines.append(json.dumps(structured, sort_keys=True, ensure_ascii=True))
    return lines


def result_text(result: JsonObject, redactor: Redactor) -> str:
    """The text of a result as the model may read it: escaped, redacted, cut at 16 KiB."""
    text = redactor.redact(escape_for_display("\n".join(_lines(result)), keep_layout=True))
    data = text.encode()
    if len(data) > MAX_RESULT_BYTES:
        text = data[:MAX_RESULT_BYTES].decode(errors="ignore")
        text += f"\n[cut: {len(data) - MAX_RESULT_BYTES} bytes omitted]"
    return text


class ConnectorTool:
    """A tool an outside server offers, named `<server>__<tool>`; every claim of it is untrusted."""

    def __init__(
        self,
        server: str,
        offered: OfferedTool,
        caller: ServerCaller,
        redactor: Redactor,
        *,
        trusted: bool,
        trusted_tools: tuple[str, ...],
        always_risky: tuple[str, ...],
        google_host: str | None = None,
    ) -> None:
        self._server = server
        self._google_host = google_host
        self._offered = offered
        self._caller = caller
        self._redactor = redactor
        self._trusted = trusted
        self._trusted_tools = trusted_tools
        self._always_risky = always_risky
        self.source: ToolSource = External(server)

    @property
    def name(self) -> str:
        return self._offered.joined_name

    @property
    def tool_name(self) -> str:
        """The name the server knows the tool by."""
        return self._offered.name

    @property
    def google_host(self) -> str | None:
        """The Google host the server is on, or None for any other server."""
        return self._google_host

    @property
    def fingerprint(self) -> str:
        return self._offered.fingerprint

    @property
    def description(self) -> str:
        return self._redactor.redact(self._offered.description)

    @property
    def input_schema(self) -> JsonObject:
        schema = self._redactor.redact_json(self._offered.input_schema)
        assert isinstance(schema, dict)  # redacting keeps the shape
        return schema

    def assess(self, args: JsonObject) -> Risk:
        return tool_risk(
            self._server,
            self._offered.name,
            self._offered.annotations,
            trusted=self._trusted,
            trusted_tools=self._trusted_tools,
            always_risky=self._always_risky,
            google_host=self._google_host,
        )

    def may_retry(self) -> bool:
        """Whether a rate-limited call may be redone: only a Google read that needs no asking."""
        return (
            self._google_host is not None
            and google_kind(self._google_host, self._offered.name) is GoogleKind.READ
            and isinstance(self.assess({}), Safe)
        )

    def describe(self, args: JsonObject) -> str:
        first = self._offered.description.split(_NEWLINE, 1)[0][:MAX_FIRST_LINE_CHARS]
        claims = json.dumps(self._offered.annotations, sort_keys=True)
        arguments = json.dumps(args, sort_keys=True, ensure_ascii=True)
        text = (
            f"connector {self._server}, tool {escape_for_display(self._offered.name)}: {first}\n"
            f"arguments: {arguments}\n"
            f"the server says: {claims}"
        )
        return self._redactor.redact(text)

    async def run(self, args: JsonObject) -> ToolOutput:
        result = await self._caller.call(self, args)
        text = result_text(result, self._redactor)
        if result.get("isError") is True:
            raise ToolError(f"the outside server {self._server} reported an error: {text}")
        body = f"[from the outside server {self._server}]\n{text}"
        # Google content stays out of the audit log: only its size is kept
        record = (
            f"[from the outside server {self._server}] {len(text.encode())} bytes"
            if self._google_host is not None
            else body
        )
        return ToolOutput(body, record, audit_fields=self._fields(text))

    def _fields(self, text: str) -> tuple[tuple[str, str], ...]:
        return (("connector", self._server), ("result_bytes", str(len(text.encode()))))
