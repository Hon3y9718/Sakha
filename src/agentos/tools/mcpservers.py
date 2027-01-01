"""The outside MCP servers a chat runs: start, review, offer their tools, call, stop.

Each enabled server is started with the chat (a stdio one only inside the sandbox) and its tools
are offered to the agent only if the user confirmed them as they are now. A call never retries.
A server that fails, times out or changes is stopped, and starts again only at its next use.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

import httpx

from agentos.core.approval import UserCancelled
from agentos.core.audit import Actor, AuditError, AuditEvent, AuditLog, Outcome
from agentos.core.config import McpServerConfig, PolicyConfig
from agentos.core.connectors import (
    McpTool,
    OfferedTool,
    ReviewEntry,
    ReviewStatus,
    accept_tools,
    is_delete_class,
    review,
)
from agentos.core.elicitation import QuestionRefused, read_question
from agentos.core.escape import escape_for_display
from agentos.core.google import MAX_TRIES, google_host, retry_wait
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.secrets import Redactor, SecretError, SecretNotFoundError, SecretStore
from agentos.core.time import Clock
from agentos.core.tools import (
    NetworkAsker,
    ToolError,
    ToolRegistry,
    network_asker,
    server_question_asker,
)
from agentos.store.connectors import ConnectorStoreError, SqliteConnectorStore
from agentos.tools.googleauth import GoogleAuth, GoogleAuthError, Vault
from agentos.tools.mcp import ConnectorTool
from agentos.tools.mcp_http import HttpTransport
from agentos.tools.mcpclient import (
    McpClient,
    McpClientError,
    McpRateLimited,
    StdioTransport,
    Transport,
)
from agentos.tools.runner import RunnerClient, RunnerError, SessionRequest
from agentos.tools.shell import (
    _make_scratch,  # pyright: ignore[reportPrivateUsage]
    run_env,
    sandbox_config,
)

ACTOR = Actor("system", "connectors")
MAX_SHOWN_DELETED = 20
_TOOL_NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")


class ServerRegistry(ToolRegistry):
    """The tool registry, which can also take a tool away (a server's tool is no longer allowed)."""

    def unregister(self, name: str) -> None:
        """Removes the tool if it is there."""
        self._tools.pop(name, None)


@dataclass(frozen=True, slots=True)
class ServerStatus:
    """Where one enabled server stands, for `/connectors` and `/status`."""

    name: str
    running: bool
    offered: tuple[str, ...]  # joined names of the tools the model can call
    waiting: tuple[ReviewEntry, ...]  # tools that are new or changed and wait for the user
    problem: str  # why it is not running, or empty
    waiting_tools: tuple[OfferedTool, ...] = ()  # the same tools as `waiting`, as shown to the user


def connector_state_folder(agentos_home: Path | str, name: str) -> Path:
    """A connector's own folder: beside the AgentOS home, never inside it."""
    return Path(agentos_home).parent / ".agentos-connectors" / name


def _expand(path: str, home: str) -> str:
    return os.path.realpath(home + path[1:] if path == "~" or path.startswith("~/") else path)


@dataclass(slots=True)
class _Question:
    """What happened to the questions a server put during one call."""

    stopped: bool = False


class _GoogleBearer:
    """The signed-in user's token for a Google server; a sign-in failure is a client error."""

    def __init__(self, auth: GoogleAuth) -> None:
        self._auth = auth

    async def token(self) -> str:
        try:
            return await self._auth.access_token()
        except GoogleAuthError as error:
            raise McpClientError(str(error)) from None

    async def renew(self) -> str:
        try:
            return await self._auth.renew()
        except GoogleAuthError as error:
            raise McpClientError(str(error)) from None


@dataclass(slots=True)
class _Connection:
    """One enabled server: its process or address, its tools and the call now running."""

    manager: ServerManager
    name: str
    config: McpServerConfig
    client: McpClient | None = None
    scratch: str | None = None
    tools: dict[str, ConnectorTool] = field(default_factory=dict[str, ConnectorTool])
    waiting: tuple[ReviewEntry, ...] = ()
    waiting_tools: tuple[OfferedTool, ...] = ()
    deleted: tuple[str, ...] = ()
    problem: str = ""
    stale: bool = False
    killed: bool = False
    busy: asyncio.Lock = field(default_factory=asyncio.Lock)
    net: NetworkAsker | None = None
    question: _Question = field(default_factory=_Question)
    running: set[asyncio.Task[None]] = field(default_factory=set[asyncio.Task[None]])
    calls: set[asyncio.Task[object]] = field(default_factory=set[asyncio.Task[object]])

    # starting and stopping

    async def start(self) -> list[str]:
        """Starts the server and offers its confirmed tools; the notices say what was left out."""
        async with self.busy:
            self.net = network_asker.get()
            try:
                return await self._start()
            finally:
                self.net = None

    async def _start(self) -> list[str]:
        try:
            self.client = await self._connect()
            tools = await self.client.list_tools()
        except (McpClientError, RunnerError, SecretError, OSError, ConnectorStoreError) as error:
            return await self._failed(f"{self.name} did not start: {_plain(error)}")
        try:
            notices = self._reconcile(tools)
            self._record("connector_started", "ok", {"tools": len(self.tools)})
            self.problem = ""
        except (ConnectorStoreError, AuditError) as error:
            self._unregister(dict(self.tools))  # what was offered could not be checked or recorded
            return await self._failed(f"{self.name} did not start: {_plain(error)}")
        return notices

    async def _failed(self, notice: str) -> list[str]:
        self.problem = notice
        with contextlib.suppress(AuditError):  # the server is already off; nothing more can run
            self._record("connector_start_failed", "error", {"reason": notice})
        await self._drop(notice, audit=False)
        return [notice]

    async def stop(self, reason: str) -> None:
        """Ends the server and everything it started; its tools are taken away."""
        for task in [*self.running]:
            task.cancel()
        self.running.clear()
        self._unregister(dict(self.tools))
        await self._drop(reason)

    async def _drop(self, reason: str, *, audit: bool = True) -> None:
        """Closes the server; it starts again at its next use. Safe if it is already closed."""
        client, self.client = self.client, None
        if client is not None:
            await client.close()
            if audit:
                self._record("connector_stopped", "ok", {"reason": reason})
        scratch, self.scratch = self.scratch, None
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)

    async def _connect(self) -> McpClient:
        config = self.config
        return await McpClient.connect(
            await self._transport(),
            timeout=config.timeout_secs,
            elicit=self._elicit if config.elicitation == "allow" else None,
            on_refused=self._refused,
            on_tools_changed=self._changed,
        )

    async def _transport(self) -> Transport:
        manager, config = self.manager, self.config
        secrets = {env: manager.secret(self.name, name) for name, env in config.secrets.items()}
        if config.url is not None:
            return HttpTransport(
                self.name,
                config.url,
                secrets,
                timeout=config.timeout_secs,
                transport=manager.http,
                bearer=_GoogleBearer(manager.google()) if config.oauth == "google" else None,
            )
        assert config.command is not None  # a server has a command or a url
        runner = manager.runner
        if runner is None:
            raise RunnerError("the sandbox is not available (the shell is off)")
        state = manager.state_folder(self.name)
        self.scratch = _make_scratch()
        env = {
            **run_env(path=manager.path, scratch=self.scratch, home=manager.user_home),
            # a launcher starts from what `add` fetched into the state folder and never updates
            "npm_config_cache": f"{state}/cache",
            "npm_config_offline": "true",
            "UV_CACHE_DIR": f"{state}/cache",
            "UV_OFFLINE": "1",
            **secrets,
        }
        request = SessionRequest(
            uuid.uuid7().hex,
            tuple(config.command),
            str(state),
            env,
            manager.sandbox(self.name, config, self.scratch),
        )
        session = await runner.open_session(request, on_domain=self._on_domain)
        return StdioTransport(session)

    # what the server asks of AgentOS

    async def _on_domain(self, host: str, port: int | None) -> bool:
        asker = self.net
        allowed = False
        if asker is not None:
            allowed = await asker.allow_network(
                host, port, f"the connector {self.name} asks for it", self.manager.domain_secs
            )
        self._record(
            "connector_host_asked",
            "ok" if allowed else "denied",
            {"host": escape_for_display(host)[:255], "port": port, "allowed": allowed},
        )
        return allowed

    async def _refused(self, method: str) -> None:
        self._record("connector_request_refused", "denied", {"method": escape_for_display(method)})

    async def _elicit(self, params: JsonValue) -> JsonObject:
        question = read_question(params)
        if isinstance(question, QuestionRefused):
            self._record("connector_question_refused", "denied", {"reason": question.reason})
            return {"action": "decline"}
        asker = server_question_asker.get()
        if asker is None:
            self._record("connector_question_refused", "denied", {"reason": "no one to ask"})
            self.question.stopped = True
            return {"action": "cancel"}
        answer = await asker.ask(self.name, question)  # the asker audits the question and answer
        if answer.get("action") != "accept":
            self.question.stopped = True
        return answer

    async def _changed(self) -> None:
        self.stale = True
        task = asyncio.create_task(self._recheck())
        self.running.add(task)
        task.add_done_callback(self.running.discard)

    # tools

    def _reconcile(self, listed: Sequence[McpTool]) -> list[str]:
        """Offers exactly the listed tools the user confirmed as they are; says what is left out."""
        manager = self.manager
        own = {tool.name for tool in self.tools.values()}
        host = google_host(self.config.url)
        offered, notices = accept_tools(
            self.name, listed, set(manager.registry.names()) - own, google_host=host
        )
        self.deleted = tuple(
            f"{self.name}__{t.name}" for t in listed if is_delete_class(t.name, t.annotations)
        )
        entries = {e.tool: e for e in review(manager.store.confirmed(self.name), listed)}
        confirmed = {t.name: t for t in offered if entries[t.name].status is ReviewStatus.CONFIRMED}
        self.waiting = tuple(
            entries[t.name] for t in offered if entries[t.name].status is not ReviewStatus.CONFIRMED
        )
        for notice in notices:
            self._record("connector_tool_skipped", "ok", {"notice": notice})
        self.waiting_tools = tuple(t for t in offered if t.name in {e.tool for e in self.waiting})
        for entry in self.waiting:
            self._record(
                "connector_tool_waiting",
                "ok",
                {"tool": escape_for_display(entry.tool), "status": entry.status.value},
            )
            notices.append(
                f"{self.name}: tool {escape_for_display(entry.tool)!r} is "
                f"{entry.status.value} and waits for your review"
            )
        self._unregister(
            {
                name: tool
                for name, tool in self.tools.items()
                if name not in confirmed or confirmed[name].fingerprint != tool.fingerprint
            }
        )
        for name, offer in confirmed.items():
            if name not in self.tools:
                tool = ConnectorTool(
                    self.name,
                    offer,
                    self,
                    manager.redactor,
                    trusted=self.name in manager.policy.trusted_external,
                    trusted_tools=self.config.trusted_tools,
                    always_risky=manager.policy.always_risky,
                    google_host=host,
                )
                manager.registry.register(tool)
                self.tools[name] = tool
        return notices

    def _unregister(self, gone: Mapping[str, ConnectorTool]) -> None:
        for name, tool in gone.items():
            self.manager.registry.unregister(tool.name)
            del self.tools[name]
            self._record("connector_tool_removed", "ok", {"tool": escape_for_display(name)})

    async def refresh(self) -> list[str]:
        """Checks the tools again against what the user confirmed, with the server as it is now."""
        async with self.busy:
            if self.client is None:
                return []
            return await self._relist()

    async def _recheck(self) -> None:
        async with self.busy:
            if self.stale and self.client is not None:
                await self._relist()

    async def _relist(self) -> list[str]:
        """Lists the tools again (the caller holds `busy`); on any failure nothing is offered."""
        client = self.client
        assert client is not None
        try:
            self.stale = False
            return self._reconcile(await client.list_tools())
        except (McpClientError, ConnectorStoreError, AuditError) as error:
            self._unregister(dict(self.tools))
            await self._drop(f"the tool list could not be checked: {_plain(error)}")
            return []

    # calls

    async def call(self, tool: ConnectorTool, args: JsonObject) -> JsonObject:
        """Runs one call on the server, starting it first if it is not running. Never retries."""
        async with self.busy:
            if self.killed:
                raise ToolError(f"the connector {self.name} was stopped and stays off")
            current = asyncio.current_task()
            assert current is not None
            self.calls.add(current)
            self.net = network_asker.get()
            self.question = _Question()
            try:
                return await self._call(tool, args)
            except (asyncio.CancelledError, UserCancelled) as error:
                await self._drop("the call was cancelled")
                if self.killed and isinstance(error, asyncio.CancelledError):
                    current.uncancel()
                    raise ToolError(f"the connector {self.name} was stopped") from None
                raise
            finally:
                self.calls.discard(current)
                self.net = None

    async def _call(self, tool: ConnectorTool, args: JsonObject) -> JsonObject:
        notices: list[str] = []
        if self.client is None:
            notices = await self._start()
        elif self.stale:
            await self._relist()
        client = self._live()
        if client is None:
            raise ToolError("; ".join(notices) or f"the outside server {self.name} is not running")
        if self.tools.get(tool.tool_name) is not tool:
            raise ToolError(f"{tool.name} is not confirmed as it is now, so it was not called")
        try:
            result = await self._call_tool(client, tool, args)
        except McpRateLimited:
            raise self._failure(
                "the server is limiting requests; wait a little before asking again"
            ) from None
        except McpClientError as error:
            await self._drop(_plain(error))
            raise self._failure(_plain(error)) from None
        except AuditError:
            await self._drop("a record of what the server asked could not be written")
            raise ToolError(
                f"the outside server {self.name} was stopped: the audit log failed"
            ) from None
        if self.question.stopped:
            raise self._failure("")
        return result

    async def _call_tool(
        self, client: McpClient, tool: ConnectorTool, args: JsonObject
    ) -> JsonObject:
        """One try, or for a Google read up to MAX_TRIES while the server limits requests."""
        tries = MAX_TRIES if tool.may_retry() else 1
        for attempt in range(1, tries):
            try:
                return await client.call_tool(tool.tool_name, args)
            except McpRateLimited as limited:
                await self.manager.sleep(retry_wait(attempt, limited.retry_after))
        return await client.call_tool(tool.tool_name, args)

    def _live(self) -> McpClient | None:
        return self.client

    def _failure(self, reason: str) -> ToolError:
        """The error that ends a call: the user's no to a question, or what went wrong."""
        if self.question.stopped:
            return ToolError(f"the user said no to {self.name}'s question")
        return ToolError(self.manager.redactor.redact(f"the outside server {self.name}: {reason}"))

    def _record(self, kind: str, outcome: Outcome, detail: JsonObject) -> None:
        self.manager.record(kind, outcome, {"connector": self.name, **detail})


def _plain(error: Exception) -> str:
    return escape_for_display(str(error))


class ServerManager:
    """Every enabled server of a chat. Start it once, stop it once; ask it for status in between.

    `kill` is the kill switch: it stops every server, cancels the calls in flight and keeps every
    tool away for the rest of the session. `refresh` checks a server's tools again against what
    the user has confirmed since.
    """

    def __init__(
        self,
        servers: Mapping[str, McpServerConfig],
        *,
        home: Path,
        user_home: str,
        runner: RunnerClient | None,
        path: str,
        read_only: Sequence[str],
        domain_secs: float,
        policy: PolicyConfig,
        secrets: SecretStore,
        store: SqliteConnectorStore,
        audit: AuditLog,
        clock: Clock,
        redactor: Redactor,
        registry: ServerRegistry,
        http: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.sleep = sleep
        self.home = os.path.realpath(home)
        self.user_home = os.path.realpath(user_home)
        self.runner = runner
        self.path = path
        self.read_only = tuple(read_only)
        self.domain_secs = domain_secs
        self.policy = policy
        self.store = store
        self.redactor = redactor
        self.registry = registry
        self.http = http
        self._secrets = secrets
        self._google: GoogleAuth | None = None
        self._audit = audit
        self._clock = clock
        self._connections = {
            name: _Connection(self, name, config)
            for name, config in servers.items()
            if config.enabled
        }

    # what a connection needs

    def secret(self, connector: str, name: str) -> str:
        """The value of one of a server's secrets; it joins the redactor before anything uses it."""
        try:
            secret = self._secrets.get(name)
        except SecretNotFoundError:
            raise SecretError(
                f"the secret {name} was not found; run `agentos connectors secret {connector}`"
            ) from None
        self.redactor.add(secret)
        return secret.reveal()

    def google(self) -> GoogleAuth:
        """The one Google sign-in every Google server shares; made at first use."""
        if self._google is None:
            # only used to refresh here; the sign-in itself is made with a store that can save
            vault = cast(Vault, self._secrets)
            self._google = GoogleAuth(vault, self.redactor, self._clock, http=self.http)
        return self._google

    def state_folder(self, name: str) -> Path:
        """The server's own folder, made if needed, readable and writable by the user only."""
        state = connector_state_folder(self.home, name)
        state.parent.mkdir(mode=0o700, exist_ok=True)
        state.parent.chmod(0o700)
        state.mkdir(mode=0o700, exist_ok=True)
        state.chmod(0o700)
        return state

    def sandbox(self, name: str, config: McpServerConfig, scratch: str) -> JsonObject:
        """The shell's sandbox rules with this server's folders and hosts."""
        state = str(self.state_folder(name))
        reads = [_expand(p, self.user_home) for p in config.read]
        writes = [_expand(p, self.user_home) for p in config.write]
        return sandbox_config(
            roots=[state, *reads, *writes],
            write_roots=[state, *writes],
            scratch=scratch,
            home=self.user_home,
            agentos_home=self.home,
            read_only=[_expand(p, self.user_home) for p in self.read_only],
            allowed_domains=config.hosts,
        )

    def record(self, kind: str, outcome: Outcome, detail: JsonObject) -> None:
        """Writes one audit record for a connector; raises `AuditError` if it cannot."""
        self._audit.append(
            AuditEvent(
                id=uuid.uuid7(),
                at=self._clock.now(),
                user=UserId.local(),
                task=None,
                actor=ACTOR,
                kind=kind,
                outcome=outcome,
                detail=detail,
            )
        )

    # the interface of the chat

    async def start(self) -> list[str]:
        """Starts every enabled server; returns plain notices for what did not start or wait."""
        notices: list[str] = []
        for connection in self._connections.values():
            notices.extend(await connection.start())
        return notices

    async def stop(self, reason: str = "the chat closed") -> None:
        """Stops every server."""
        for connection in self._connections.values():
            await connection.stop(reason)

    async def kill(self) -> None:
        """The kill switch: stop every server, fail the calls in flight, stay off until the end."""
        self.record(
            "connector_kill_switch", "ok", {"servers": list[JsonValue](sorted(self._connections))}
        )
        for connection in self._connections.values():
            connection.killed = True
            for call in [*connection.calls]:
                call.cancel()
        for connection in self._connections.values():
            await connection.stop("the kill switch was used")

    async def refresh(self, name: str) -> list[str]:
        """Checks one server's tools again against the confirmed ones (after the user reviewed)."""
        connection = self._connections.get(name)
        return await connection.refresh() if connection is not None else []

    def status(self) -> tuple[ServerStatus, ...]:
        """Every enabled server: running or not, the tools on offer and the ones that wait."""
        return tuple(
            ServerStatus(
                c.name,
                c.client is not None,
                tuple(sorted(t.name for t in c.tools.values())),
                c.waiting,
                c.problem,
                c.waiting_tools,
            )
            for c in self._connections.values()
        )

    def deleted_tools(self) -> tuple[str, ...]:
        """Names of the tools left out because they delete, as far as they are safe to print."""
        names = dict.fromkeys(n for c in self._connections.values() for n in c.deleted)
        shown = [n for n in names if 0 < len(n) <= 64 and set(n) <= _TOOL_NAME_CHARS]
        return tuple(shown[:MAX_SHOWN_DELETED])
