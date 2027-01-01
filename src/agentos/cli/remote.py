"""`agentos remote`: this computer as a paired device of a headless server."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import cast
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx
from keyring.errors import NoKeyringError
from pydantic import ValidationError
from textual.app import App, ComposeResult
from textual.widgets import Static

from agentos.cli.approval import TerminalApprover
from agentos.cli.render import Failure, Interrupted, ToolLine, ToolResult, block_for
from agentos.cli.startup import Env
from agentos.core.approval import ApprovalAnswer, ApprovalRequest, UserChannel
from agentos.core.config import ServerConfig
from agentos.core.escape import escape_for_display
from agentos.core.ids import TaskId, UserId
from agentos.core.reporter import AgentEvent, TaskFinished, ToolFinished, ToolStarted
from agentos.core.task import Cancelled, Failed, Succeeded

SERVICE = "agentos-remote"
ENTRY = "server"
INTERRUPTED = 130
TIMEOUT = httpx.Timeout(30.0, read=60.0)  # an idle event stream still sends a keep-alive each 15 s
_ANSWERS = {ApprovalAnswer.APPROVED: "approve", ApprovalAnswer.DENIED: "deny"}


class RemoteError(Exception):
    """Something the user can fix or must know; the message is safe to print."""


def check_url(url: str) -> str:
    """The server address to use, or `RemoteError`.

    Plain HTTP is allowed only to this machine, Tailscale and private networks; HTTPS to any host.
    """
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise RemoteError("that is not a server address") from None
    host = parts.hostname
    if parts.scheme not in ("http", "https") or not host:
        raise RemoteError("the server address must start with http:// or https://")
    if parts.username or parts.password:
        raise RemoteError("the server address must not contain a user name or password")
    if parts.scheme == "http" and host != "localhost" and not _private(host):
        raise RemoteError(
            "plain http is allowed only to this computer, Tailscale and private network "
            "addresses; use https for any other server"
        )
    shown = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{shown}{f':{port}' if port else ''}{parts.path.rstrip('/')}"


def _private(host: str) -> bool:
    try:
        ServerConfig(listen=host)
    except ValidationError:
        return False
    return True


def _keychain_error() -> RemoteError:
    return RemoteError("the keychain could not be used; this computer cannot keep a pairing")


def _save(env: Env, url: str, token: str) -> None:
    value = json.dumps({"url": url, "token": token})
    try:
        env.keychain.set_password(SERVICE, ENTRY, value)
        kept = env.keychain.get_password(SERVICE, ENTRY)
    except NoKeyringError:
        raise RemoteError("this computer has no keychain to keep the pairing in") from None
    except Exception:  # noqa: BLE001 - the backend's own text is not shown, it may be anything
        raise _keychain_error() from None
    if kept != value:
        raise _keychain_error()


def _load(env: Env) -> tuple[str, str]:
    """The saved server address and token, or `RemoteError` if this computer is not paired."""
    unpaired = RemoteError("this computer is not paired: run `agentos remote add URL` first")
    try:
        value = env.keychain.get_password(SERVICE, ENTRY)
    except NoKeyringError:
        raise unpaired from None
    except Exception:  # noqa: BLE001 - the backend's own text is not shown, it may be anything
        raise _keychain_error() from None
    if value is None:
        raise unpaired
    try:
        saved = cast("dict[str, str]", json.loads(value))
        return check_url(saved["url"]), saved["token"]
    except ValueError, KeyError, TypeError:
        raise RemoteError("the saved pairing is damaged: run `agentos remote add URL`") from None


def open_client(env: Env) -> httpx.AsyncClient:
    """A client for the paired server that sends the token; `RemoteError` if not paired."""
    url, token = _load(env)
    return httpx.AsyncClient(
        base_url=url,
        headers={"Authorization": f"Bearer {token}"},
        transport=env.remote_transport,
        timeout=TIMEOUT,
    )


def _fail(response: httpx.Response) -> RemoteError:
    match response.status_code:
        case 401:
            return RemoteError("the server did not accept this computer: run `agentos remote add`")
        case 429:
            return RemoteError("the server says too many tries: wait a while")
        case _:
            pass
    try:
        said = cast("dict[str, object]", response.json()).get("error")
    except ValueError:
        said = None
    detail = f": {escape_for_display(said)}" if isinstance(said, str) else ""
    return RemoteError(f"the server refused ({response.status_code}){detail}")


def _unexpected() -> RemoteError:
    return RemoteError("the server sent something unexpected")


async def remote_add(env: Env, url: str) -> int:
    """Pairs this computer with the server at `url`; the token goes to the keychain only."""
    try:
        base = check_url(url)
        if not env.interactive:
            raise RemoteError("pairing needs a terminal to type the code in")
        code = env.ask_secret("pairing code (from `agentos devices add NAME --kind device`): ")
        async with httpx.AsyncClient(
            base_url=base, transport=env.remote_transport, timeout=TIMEOUT
        ) as client:
            response = await client.post("/pair", json={"code": code.strip()})
        if response.status_code == 401:
            raise RemoteError("the server did not accept that code: it may be wrong or used")
        if response.status_code != 200:
            raise _fail(response)
        try:
            paired = cast("dict[str, str]", response.json())
            name, kind, token = paired["name"], paired["kind"], paired["token"]
        except ValueError, KeyError, TypeError:
            raise _unexpected() from None
        if kind != "device":
            raise RemoteError("that code was made for a client: make one with --kind device")
        _save(env, base, token)
        env.out(f"paired as {escape_for_display(name)}")
        return 0
    except httpx.HTTPError:
        env.err("could not reach the server")
    except RemoteError as error:
        env.err(str(error))
    return 1


async def _events(response: httpx.Response) -> AsyncIterator[tuple[str, dict[str, object]]]:
    """The events of a server-sent stream, each as its name and JSON."""
    kind, data = "", ""
    async for line in response.aiter_lines():
        if line == "":
            if kind and data:
                try:
                    parsed = cast("object", json.loads(data))
                except ValueError:
                    parsed = None
                if isinstance(parsed, dict):
                    yield kind, cast("dict[str, object]", parsed)
            kind, data = "", ""
        elif line.startswith("event: "):
            kind = line.removeprefix("event: ")
        elif line.startswith("data: "):
            data = line.removeprefix("data: ")


def _text(data: dict[str, object], key: str) -> str:
    value = data.get(key)
    return value if isinstance(value, str) else ""


def _agent_event(kind: str, data: dict[str, object], task: TaskId) -> AgentEvent | None:
    """The agent event a stream event stands for, so it is shown exactly as in the chat."""
    where = (task, "", 0)  # which agent and step are not shown, so they are not read
    match kind:
        case "tool_started":
            return ToolStarted(*where, "", _text(data, "tool"), _text(data, "summary"))
        case "tool_finished":
            return ToolFinished(*where, "", "", data.get("ok") is True, _text(data, "brief"))
        case "task_finished":
            match _text(data, "status"):
                case "succeeded":
                    return TaskFinished(*where, Succeeded(_text(data, "reply")))
                case "failed":
                    return TaskFinished(*where, Failed(_text(data, "reason")))
                case _:
                    return TaskFinished(*where, Cancelled())
        case _:
            return None


def _show(env: Env, event: AgentEvent) -> int | None:
    """Prints one event the way `agentos run` and the chat do; the exit code once it is the end."""
    if isinstance(event, TaskFinished) and isinstance(event.status, Succeeded):
        env.out(escape_for_display(event.status.reply, keep_layout=True))
        return 0
    match block_for(event):
        case ToolLine(name, summary):
            env.err(f"{name}({summary})")
        case ToolResult(brief, ok):
            env.err(f"  {brief}" if ok else f"  failed: {brief}")
        case Failure(reason):
            env.err(f"the task failed: {reason}")
            return 1
        case Interrupted():
            env.err("the task was cancelled")
            return INTERRUPTED
        case _:
            pass
    return None


async def remote_run(env: Env, text: str) -> int:
    """Sends `text` as a task and shows its events until it ends."""
    try:
        async with open_client(env) as client, client.stream("GET", "/events") as stream:
            if stream.status_code != 200:
                await stream.aread()
                raise _fail(stream)
            sent = await client.post("/tasks", json={"text": text})
            if sent.status_code != 202:
                raise _fail(sent)
            try:
                task = TaskId.parse(cast("dict[str, str]", sent.json())["id"])
            except ValueError, KeyError, TypeError:
                raise _unexpected() from None
            env.err(f"task {task}")
            async for kind, data in _events(stream):
                if data.get("task") != str(task):
                    continue
                if kind == "approval_asked":
                    env.err("waiting for your approval: run `agentos remote approvals`")
                    continue
                event = _agent_event(kind, data, task)
                if event is not None and (code := _show(env, event)) is not None:
                    return code
        env.err(f"lost the connection; task {task} may still be running on the server")
    except httpx.HTTPError:
        env.err("could not reach the server, or it stopped answering")
    except RemoteError as error:
        env.err(str(error))
    return 1


_ANSWERED_ON = {
    "phone": "on the phone",
    "cli": "in the terminal",
    "web": "in the browser",
    "desktop": "on the desktop",
}


def _too_late(response: httpx.Response) -> str:
    """What the server said about an answer that came too late, in plain words."""
    try:
        body = cast("dict[str, object]", response.json())
        if body.get("result") == "ended":
            return "expired"
        channel = body.get("answered_on")
        if body.get("result") == "already_decided" and isinstance(channel, str):
            return f"already answered {_ANSWERED_ON.get(channel, escape_for_display(channel))}"
    except ValueError, AttributeError:
        pass
    return "already answered, or no longer waiting"


class ApprovalsApp(App[None]):
    """Asks, one at a time, about each request waiting on the server and sends the answers."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        super().__init__(ansi_color=True)
        self._client = client
        self.notes: list[str] = []
        self.failed = False

    def compose(self) -> ComposeResult:
        yield Static("Approvals waiting on the server")

    def on_mount(self) -> None:
        self.run_worker(self._work())

    async def _work(self) -> None:
        try:
            asked = TerminalApprover(self)
            seen: set[UUID] = set()
            while waiting := [r for r in await self._pending() if r.id not in seen]:
                for request in waiting:
                    seen.add(request.id)
                    decision = await asked.request(request)
                    if decision.answer not in _ANSWERS:
                        self.notes.append("stopped: that request was left waiting")
                        self.failed = True
                        return
                    await self._answer(request, decision.answer, decision.comment)
            if not seen:
                self.notes.append("nothing is waiting for your approval")
        except httpx.HTTPError:
            self.notes.append("could not reach the server, or it stopped answering")
            self.failed = True
        except RemoteError as error:
            self.notes.append(str(error))
            self.failed = True
        finally:
            self.exit()

    async def _pending(self) -> list[ApprovalRequest]:
        response = await self._client.get("/approvals")
        if response.status_code != 200:
            raise _fail(response)
        try:
            return [
                ApprovalRequest(
                    UUID(item["id"]),
                    TaskId.parse(item["task"]),
                    UserId.local(),
                    item["tool"],
                    item["summary"],
                    item["reason"],
                    item["agent"],
                )
                for item in cast("list[dict[str, str]]", response.json()["approvals"])
            ]
        except ValueError, KeyError, TypeError, AttributeError:
            raise _unexpected() from None

    async def _answer(
        self, request: ApprovalRequest, answer: ApprovalAnswer, comment: str | None
    ) -> None:
        body = {"answer": _ANSWERS[answer], "channel": UserChannel.DESKTOP.value}
        if comment:
            body["comment"] = comment
        response = await self._client.post(f"/approvals/{request.id}", json=body)
        if response.status_code == 200:
            self.notes.append("approved" if answer is ApprovalAnswer.APPROVED else "denied")
        elif response.status_code in (404, 409):
            self.notes.append(f"{_too_late(response)}: nothing was changed")
        else:
            raise _fail(response)


async def remote_approvals(env: Env) -> int:
    """Puts each pending request on the server through the approval dialog."""
    try:
        async with open_client(env) as client:
            app = ApprovalsApp(client)
            await app.run_async()
    except RemoteError as error:
        env.err(str(error))
        return 1
    for note in app.notes:
        (env.err if app.failed else env.out)(note)
    return 1 if app.failed else 0


def _refusal(response: httpx.Response) -> RemoteError:
    """The server's own one-sentence reason for refusing a settings change, escaped."""
    if response.status_code in (400, 403):
        try:
            said = cast("dict[str, object]", response.json()).get("error")
        except ValueError:
            said = None
        if isinstance(said, str):
            return RemoteError(escape_for_display(said))
    return _fail(response)


def _json(response: httpx.Response) -> dict[str, object]:
    try:
        body = cast("object", response.json())
    except ValueError:
        raise _unexpected() from None
    if not isinstance(body, dict):
        raise _unexpected()
    return cast("dict[str, object]", body)


async def _settings(client: httpx.AsyncClient) -> tuple[list[dict[str, object]], dict[str, bool]]:
    response = await client.get("/api/config")
    if response.status_code != 200:
        raise _fail(response)
    body = _json(response)
    try:
        return (
            cast("list[dict[str, object]]", body["settings"]),
            cast("dict[str, bool]", body["keys"]),
        )
    except KeyError:
        raise _unexpected() from None


def _show_settings(env: Env, rows: list[dict[str, object]], keys: dict[str, bool]) -> None:
    for row in rows:
        when = "applies now" if row.get("applies_now") is True else "after restart"
        name, value, default = (
            escape_for_display(str(row.get(k))) for k in ("name", "value", "default")
        )
        env.out(f"{name} = {value}  (default {default}; {when})")
    for provider, is_set in keys.items():
        env.out(f"key {escape_for_display(provider)}: {'set' if is_set else 'not set'}")


async def _set(env: Env, client: httpx.AsyncClient, name: str, value: str) -> None:
    rows, _keys = await _settings(client)
    widens = any(r.get("name") == name and r.get("tier") == "widens" for r in rows)
    if widens:
        sent = await client.post("/api/config/requests", json={"name": name, "value": value})
        if sent.status_code != 202:
            raise _refusal(sent)
        env.out(
            "this widens what AgentOS may do, so approval is needed: approve it on your own "
            "device (the server's terminal, the desktop or the phone)"
        )
        return
    sent = await client.put(f"/api/config/{quote(name, safe='')}", json={"value": value})
    if sent.status_code != 200:
        raise _refusal(sent)
    now = _json(sent).get("applies_now") is True
    env.out("changed; applies now" if now else "changed; a restart of the server is needed")


async def _key(env: Env, client: httpx.AsyncClient, provider: str) -> None:
    if not env.interactive:
        raise RemoteError("a key is typed in a terminal, in a hidden prompt")
    key = env.ask_secret(f"{provider} key (what you type is hidden): ").strip()
    path = f"/api/keys/{quote(provider, safe='')}"
    begun = await client.post(path, json={"key": key})
    if begun.status_code != 200:
        raise _refusal(begun)
    ident = _json(begun).get("confirmation")
    if not isinstance(ident, str):
        raise _unexpected()
    if (
        env.ask(f"save this key for {escape_for_display(provider)}? type yes to confirm: ")
        .strip()
        .lower()
        != "yes"
    ):
        raise RemoteError("the key was not saved")
    done = await client.post(f"{path}/confirm", json={"confirmation": ident})
    if done.status_code != 200:
        raise _refusal(done)
    env.out(f"key set for {escape_for_display(provider)}")


async def remote_config(env: Env, words: list[str]) -> int:
    """`show`, `set NAME VALUE` or `key PROVIDER` on the paired server's settings."""
    try:
        async with open_client(env) as client:
            match words:
                case ["show"]:
                    rows, keys = await _settings(client)
                    _show_settings(env, rows, keys)
                case ["set", name, value]:
                    await _set(env, client, name, value)
                case ["key", provider]:
                    await _key(env, client, provider)
                case _:
                    raise RemoteError("remote config takes show, set NAME VALUE or key PROVIDER")
        return 0
    except httpx.HTTPError:
        env.err("could not reach the server")
    except RemoteError as error:
        env.err(str(error))
    return 1
