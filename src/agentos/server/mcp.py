"""AgentOS as an MCP server for other agents: four tools over `POST /mcp`, client tokens only."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from importlib.metadata import version
from typing import cast

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from agentos.core.agent import CLIENT_START_TOOL
from agentos.core.devices import DeviceKind
from agentos.core.escape import escape_for_display
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.mcp import (
    INVALID_REQUEST,
    REQUESTED_REVISION,
    Failure,
    Notification,
    ProtocolError,
    Result,
    read_message,
    write_message,
)
from agentos.core.mcp import Request as RpcRequest
from agentos.core.pending import PendingApprovals
from agentos.core.secrets import Redactor
from agentos.core.task import Cancelled, Failed, Running, Sender, Succeeded, Task
from agentos.server.auth import ApiAudit, Authenticator, read_limited, too_large
from agentos.server.tasks import LIST_LIMIT, TaskReader, TaskRefused, Tasks, can_see

SESSION_HEADER = "Mcp-Session-Id"
MAX_SESSIONS_PER_CLIENT = 16
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
_SCAN_LIMIT = 1000  # how far back to look for the tasks a caller may see
_ENVELOPE = 1024  # room for the JSON-RPC wrapper around the largest task text
_KNOWN_METHODS = frozenset(
    {"initialize", "ping", "tools/list", "tools/call", "notifications/initialized"}
)
_VIA: JsonObject = {"via": "mcp"}


_TOOLS: dict[str, tuple[str, tuple[str, ...]]] = {
    "run_task": (
        "Start a task for the user. It waits for the user's yes before it starts; "
        "returns its id at once.",
        ("prompt",),
    ),
    "task_status": ("Read the state and the reply of one of your tasks.", ("id",)),
    "list_tasks": ("List your newest tasks.", ()),
    "cancel_task": ("Cancel one of your running tasks.", ("id",)),
}
_FIELDS = {name: frozenset(fields) for name, (_, fields) in _TOOLS.items()}


def _tool(name: str, description: str, fields: tuple[str, ...]) -> JsonObject:
    properties: dict[str, JsonValue] = {f: {"type": "string"} for f in fields}
    schema: JsonObject = {
        "type": "object",
        "properties": properties,
        "required": list(fields),
        "additionalProperties": False,
    }
    return {"name": name, "description": description, "inputSchema": schema}


_TOOL_LIST = [_tool(name, text, fields) for name, (text, fields) in _TOOLS.items()]


@dataclass(frozen=True, slots=True)
class _Answer:
    """What to reply, which tool it was about, and why it was refused (None if it was not)."""

    reply: Result | Failure
    tool: str | None = None
    refused: str | None = None


def _text(id_: int | str, text: str, *, error: bool) -> Result:
    return Result(id_, {"content": [{"type": "text", "text": text}], "isError": error})


def _failure(status: int, id_: int | str | None, code: int, message: str) -> Response:
    return Response(
        write_message(Failure(id_, code, message)),
        status_code=status,
        media_type="application/json",
    )


class McpServer:
    """Sessions and tools for callers; the tasks are the API's own, so every limit applies."""

    def __init__(
        self,
        auth: Authenticator,
        tasks: Tasks,
        reader: TaskReader,
        pending: PendingApprovals,
        redactor: Redactor,
        audit: ApiAudit,
        user: UserId,
    ) -> None:
        self._auth = auth
        self._tasks = tasks
        self._reader = reader
        self._pending = pending
        self._redactor = redactor
        self._audit = audit
        self._user = user
        self._sessions: dict[str, Sender] = {}  # session id to its client, oldest first

    def routes(self) -> list[Route]:
        required = self._auth.required
        return [
            Route("/mcp", required(self.post), methods=["POST"]),
            Route("/me", required(self.me), methods=["GET"]),
        ]

    async def me(self, _request: Request, sender: Sender) -> Response:
        return JSONResponse({"name": sender.name, "kind": sender.kind.value})

    def _record(self, sender: Sender, kind: str, method: str, **detail: JsonValue) -> None:
        shown = method if method in _KNOWN_METHODS else "unknown"
        self._audit.record(sender, kind, None, {"method": shown, **detail})

    def _refuse(self, sender: Sender, why: str, response: Response, method: str = "") -> Response:
        self._record(sender, "mcp_refused", method, refused=why)
        return response

    async def post(self, request: Request, sender: Sender) -> Response:
        if sender.kind is not DeviceKind.CLIENT:
            reason = "this endpoint is for client tokens: make one with `agentos devices add`"
            return self._refuse(
                sender, "wrong token kind", JSONResponse({"error": reason}, status_code=403)
            )
        body = await read_limited(request, self._tasks.max_body + _ENVELOPE)
        if body is None:
            return self._refuse(sender, "too large", too_large())
        message = read_message(body)
        if isinstance(message, ProtocolError):
            failure = _failure(400, message.id, message.code, message.message)
            return self._refuse(sender, "bad message", failure)
        method = message.method if isinstance(message, RpcRequest | Notification) else ""
        id_ = message.id if isinstance(message, RpcRequest) else None
        if isinstance(message, RpcRequest) and method == "initialize":
            session = self._open(sender)
            self._record(sender, "mcp_request", method, result="ok")
            result = Result(message.id, _initialized())
            return Response(
                write_message(result),
                media_type="application/json",
                headers={SESSION_HEADER: session},
            )
        sent = request.headers.get(SESSION_HEADER)
        if sent is None:
            why = "send initialize first, then use the session id it gives"
            return self._refuse(
                sender, "no session", _failure(400, id_, INVALID_REQUEST, why), method
            )
        if not (owner := self._sessions.get(sent)) or not owner.is_same_device(sender):
            failure = _failure(404, id_, INVALID_REQUEST, "unknown session: send initialize again")
            return self._refuse(sender, "unknown session", failure, method)
        if not isinstance(message, RpcRequest):
            self._record(sender, "mcp_request", method, result="ok")
            return Response(status_code=202)
        answer = await self._dispatch(sender, message)
        detail: JsonObject = {"tool": answer.tool}
        if answer.refused is not None:
            detail["refused"] = answer.refused
        elif isinstance(answer.reply, Result):
            failed = cast("JsonObject", answer.reply.result).get("isError") is True
            detail["result"] = "error" if failed else "ok"
        if isinstance(answer.reply, Failure):
            detail["code"] = answer.reply.code
        kind = "mcp_request" if answer.refused is None else "mcp_refused"
        self._record(sender, kind, method, **detail)
        return Response(write_message(answer.reply), media_type="application/json")

    def _open(self, client: Sender) -> str:
        """A new session for `client`; its oldest ones go once it has too many."""
        mine = [s for s, owner in self._sessions.items() if owner.is_same_device(client)]
        for old in mine[: max(0, len(mine) - MAX_SESSIONS_PER_CLIENT + 1)]:
            del self._sessions[old]
        session = secrets.token_urlsafe(24)
        self._sessions[session] = client
        return session

    async def _dispatch(self, sender: Sender, message: RpcRequest) -> _Answer:
        match message.method:
            case "ping":
                return _Answer(Result(message.id, {}))
            case "tools/list":
                return _Answer(Result(message.id, {"tools": list(_TOOL_LIST)}))
            case "tools/call":
                return await self._call(sender, message)
            case _:
                return _Answer(
                    Failure(message.id, METHOD_NOT_FOUND, "method not found"),
                    None,
                    "unknown method",
                )

    async def _call(self, sender: Sender, message: RpcRequest) -> _Answer:
        params = message.params
        name = params.get("name") if isinstance(params, dict) else None
        if not isinstance(name, str) or name not in _FIELDS:
            failure = Failure(message.id, INVALID_PARAMS, "unknown tool")
            return _Answer(failure, None, "unknown tool")
        arguments = params.get("arguments", {}) if isinstance(params, dict) else {}
        if (
            not isinstance(arguments, dict)
            or arguments.keys() != _FIELDS[name]
            or not all(isinstance(v, str) for v in arguments.values())
        ):
            wanted = ", ".join(sorted(_FIELDS[name])) or "no arguments"
            reply = _text(message.id, f"{name} takes exactly: {wanted} (text)", error=True)
            return _Answer(reply, name, "bad arguments")
        args = cast("dict[str, str]", arguments)
        text, error = await self._run_tool(sender, name, args)
        return _Answer(_text(message.id, text, error=error), name)

    async def _run_tool(self, sender: Sender, name: str, args: dict[str, str]) -> tuple[str, bool]:
        if name == "run_task":
            try:
                task_id = await self._tasks.start(args["prompt"], sender, _VIA)
            except TaskRefused as refused:
                return refused.reason, True
            return (
                f"task {task_id} waits for the user's yes before it starts; "
                "check it with task_status",
                False,
            )
        if name == "list_tasks":
            seen = [
                t for t in self._reader.recent(self._user, _SCAN_LIMIT) if can_see(sender, t.origin)
            ][:LIST_LIMIT]
            lines = [f"{t.id} {self._describe(t).partition('\n')[0]}" for t in seen]
            return "\n".join(lines) or "no tasks", False
        task = self._tasks.find(args["id"], sender)
        if task is None:
            return "task not found", True
        if name == "task_status":
            return self._describe(task), False
        if not await self._tasks.stop(task.id, sender, _VIA):
            return "the task is not running", True
        return "cancelled", False

    def _shown(self, text: str) -> str:
        return escape_for_display(self._redactor.redact(text), keep_layout=True)

    def _describe(self, task: Task) -> str:
        match task.status:
            case Running():
                tool = next((r.tool for r in self._pending.pending() if r.task == task.id), None)
                if tool is None:
                    return "running"
                if tool == CLIENT_START_TOOL:
                    return "running: waiting for the user's yes to start"
                return f"running: waiting for the user's approval for {escape_for_display(self._redactor.redact(tool))}"  # noqa: E501
            case Succeeded(reply, denied=str(what)):
                return f"denied: the user said no to {self._shown(what)}\n{self._shown(reply)}"
            case Succeeded(reply):
                return f"succeeded\n{self._shown(reply)}"
            case Failed(reason):
                return f"failed: {self._shown(reason)}"
            case Cancelled():
                return "cancelled"


def _initialized() -> JsonObject:
    return {
        "protocolVersion": REQUESTED_REVISION,
        "capabilities": {"tools": {}},
        "serverInfo": {"name": "agentos", "version": version("agentos")},
    }
