"""`agentos connectors`: add, list, enable, disable, remove outside tool servers, and secrets.

Only these commands change a connector; no tool the model is offered can. Every change is written
to the audit log first, and nothing changes if that fails. No server is started here.
"""

from __future__ import annotations

import asyncio
import os
import shlex
import shutil
import tempfile
import uuid
from collections.abc import Callable, MutableMapping, Sequence
from contextlib import closing, suppress
from pathlib import Path
from typing import Literal, cast
from urllib.parse import urlsplit

import tomlkit
from pydantic import ValidationError
from tomlkit.exceptions import TOMLKitError

from agentos.cli.home import (
    CONFIG_NAME,
    DATABASE_NAME,
    HomeError,
    _replace,  # pyright: ignore[reportPrivateUsage]
    read_config,
)
from agentos.cli.startup import Env, open_home, secret_store
from agentos.core.audit import Actor, AuditEvent, AuditLog, Outcome
from agentos.core.config import (
    Config,
    ConfigError,
    McpServerConfig,
    default_secret_name,
    parse_config,
)
from agentos.core.connectors import ConnectorError, check_connector_name
from agentos.core.escape import escape_for_display
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.models import DEFAULT_MODEL, Provider
from agentos.core.secrets import Redactor, Secret, SecretError
from agentos.core.time import SystemClock
from agentos.store.audit import SqliteAuditLog
from agentos.store.connectors import ConnectorStoreError, SqliteConnectorStore
from agentos.tools.googleauth import REFRESH_TOKEN
from agentos.tools.mcpservers import connector_state_folder
from agentos.tools.runner import RunnerClient, RunnerError, RunRequest
from agentos.tools.shell import _RUNNER_SCRIPT  # pyright: ignore[reportPrivateUsage]

USAGE = (
    "usage: connectors [list | add NAME [--host H] [--read DIR] [--write DIR] [--secret NAME=VAR]"
    " [--timeout SECS] (--url HTTPS_ADDRESS | -- PROGRAM ARGS...) | enable NAME | disable NAME"
    " | remove NAME | off --all | secret NAME [SECRET_NAME]]"
)
ACTOR = Actor("user", "cli")
FETCH_SECS = 300.0
TRIES = 3
_YES = frozenset({"y", "yes"})
_NPM_HOSTS = ("registry.npmjs.org",)
_PYTHON_HOSTS = ("pypi.org", "files.pythonhosted.org")
_questions = {"allow": "allowed", "refuse": "refused"}
_CONTAINERS = frozenset({"docker", "podman"})
_PACKAGE_OPTIONS = frozenset({"-p", "--package", "--from", "--with"})
_SUBCOMMANDS = {"pipx": "run", "pnpm": "dlx", "yarn": "dlx", "npm": "exec"}
_LAUNCHERS = frozenset({"npx", "bunx", "uvx", *_SUBCOMMANDS, *_CONTAINERS})


class ConnectorsCommandError(Exception):
    """The command cannot go on. The message is safe to print and nothing was changed."""


class ConnectorsUsageError(ConnectorsCommandError):
    """The words are not a `connectors` command; the message says what is wrong."""


_ACTION_NEEDS = {
    "list": "list takes no arguments",
    "add": "add needs NAME, then --url HTTPS_ADDRESS or -- PROGRAM ARGS",
    "enable": "enable needs one NAME",
    "disable": "disable needs one NAME",
    "remove": "remove needs one NAME",
    "off": "off needs --all",
    "secret": "secret needs NAME and at most one SECRET_NAME",
}


def run_connectors(env: Env, words: Sequence[str]) -> int:
    """Runs one `connectors` command and returns the exit code."""
    try:
        match list(words):
            case [] | ["list"]:
                return _list(env)
            case ["add", name, *rest]:
                return _add(env, name, rest)
            case ["enable", name]:
                return _switch(env, name, on=True)
            case ["disable", name]:
                return _switch(env, name, on=False)
            case ["remove", name]:
                return _remove(env, name)
            case ["off", "--all"]:
                return _off_all(env)
            case ["secret", name, *which] if len(which) <= 1:
                return _secret(env, name, which[0] if which else None)
            case _:
                action = words[0]
                raise ConnectorsUsageError(_ACTION_NEEDS.get(action, f"unknown action: {action}"))
    except ConnectorsUsageError as error:
        env.err(escape_for_display(f"connectors: {error}"))
        env.err(USAGE)
        return 2
    except ConnectorsCommandError as error:
        env.err(str(error))
        return 1


def _list(env: Env) -> int:
    config = _config(open_home(env))
    if not config.connectors.mcp:
        env.out("connectors: none")
        return 0
    for name, server in config.connectors.mcp.items():
        kind = "command" if server.command is not None else "url"
        tools = ", ".join(map(escape_for_display, server.trusted_tools)) or "none"
        hosts = ", ".join(map(escape_for_display, _reach(server))) or "none"
        signed_in = server.oauth != "google" or _has_google_sign_in(env, config)
        env.out(
            f"{name}  {kind}  {'on' if server.enabled else 'off'}  hosts: {hosts}  "
            f"trusted tools: {tools}  questions: {_questions[server.elicitation]}"
            + ("" if signed_in else "  not connected")
        )
    return 0


def _has_google_sign_in(env: Env, config: Config) -> bool:
    try:
        secret_store(env, config).get(REFRESH_TOKEN)
    except SecretError:
        return False
    return True


def _config(home: Path) -> Config:
    text = read_config(home)
    return (
        parse_config(text)
        if text is not None
        else Config.model_validate({"model": str(DEFAULT_MODEL)})
    )


def _reach(server: McpServerConfig) -> tuple[str, ...]:
    """The hosts the server may reach: its own address and the ones listed."""
    own = (urlsplit(server.url).hostname or "",) if server.url else ()
    return tuple(dict.fromkeys((*own, *server.hosts)))


# add


def _add(env: Env, name: str, rest: Sequence[str]) -> int:
    if not env.interactive:
        raise ConnectorsCommandError("this needs a terminal to ask you, so nothing was added")
    options, command = _split_add(rest)
    home = open_home(env)
    config = _config(home)
    server = _plan(home, config, name, options, command)
    state = _state_folder(home, name)
    specs = _fetch_specs(server)
    for line in _describe(name, server, state, specs):
        env.out(line)
    if env.ask("Add it? [y/N] ").strip().lower() not in _YES:
        env.out("nothing was added")
        return 1
    asks = env.ask("Allow this server to ask you questions? [y/N] ").strip().lower() in _YES
    server = server.model_copy(update={"elicitation": "allow" if asks else "refuse"})
    values = {secret: _ask_value(env, secret) for secret in server.secrets}
    text = _with_block(home, name, server)
    detail: JsonObject = {
        "connector": name,
        "kind": "command" if server.command is not None else "url",
        "program": escape_for_display(server.command[0]) if server.command else None,
        "hosts": list[JsonValue](map(escape_for_display, _reach(server))),
        "secrets": list[JsonValue](sorted(server.secrets)),
        "elicitation": server.elicitation,
    }
    with closing(SqliteAuditLog(home / DATABASE_NAME, Redactor([]))) as audit:

        def change() -> None:
            state.mkdir(mode=0o700, parents=True, exist_ok=True)
            state.chmod(0o700)
            for spec in specs:
                _fetch(env, state, spec)
            _save_secrets(env, config, values)
            _save(home, name, text)

        _audited(audit, "connector_added", detail, change)
    env.out(f"added {name} (it is off: run `agentos connectors enable {name}` to turn it on)")
    return 0


def _split_add(rest: Sequence[str]) -> tuple[dict[str, list[str]], list[str]]:
    """The options before `--`, by name, and the command after it; checks their shape only."""
    options: dict[str, list[str]] = {}
    words = list(rest)
    command: list[str] = []
    if "--" in words:
        cut = words.index("--")
        words, command = words[:cut], words[cut + 1 :]
    for index in range(0, len(words), 2):
        flag = words[index]
        if flag not in ("--url", "--host", "--read", "--write", "--secret", "--timeout"):
            raise ConnectorsUsageError(f"unknown option for add: {flag}")
        if index + 1 == len(words):
            raise ConnectorsUsageError(f"{flag} needs a value")
        options.setdefault(flag, []).append(words[index + 1])
    url = options.get("--url", [])
    if len(url) > 1 or len(options.get("--timeout", [])) > 1:
        raise ConnectorsUsageError("--url and --timeout may each be given once")
    if bool(url) == bool(command):
        raise ConnectorsUsageError("add needs either --url HTTPS_ADDRESS or -- PROGRAM ARGS")
    return options, command


def _plan(
    home: Path, config: Config, name: str, options: dict[str, list[str]], command: list[str]
) -> McpServerConfig:
    """The server the words describe, checked whole, or `ConnectorsCommandError` saying why not."""
    url = options.get("--url", [])
    try:
        check_connector_name(name)
    except ConnectorError as error:
        raise ConnectorsCommandError(str(error)) from None
    if name in config.connectors.mcp:
        raise ConnectorsCommandError(f"there is already a connector called {name}")
    secrets: dict[str, str] = {}
    for item in options.get("--secret", []):
        secret, equals, target = item.partition("=")
        if not equals or secret in secrets:
            raise ConnectorsCommandError("--secret takes NAME=VARIABLE (or header), once per name")
        secrets[secret] = target
    taken = {default_secret_name(p) for p in Provider} | set(config.secrets.values())
    if clash := sorted(taken & secrets.keys()):
        raise ConnectorsCommandError(
            f"{clash[0]} is the name of a model provider's key and cannot be used here"
        )
    fields: dict[str, object] = {
        "command": tuple(command) if command else None,
        "url": url[0] if url else None,
        "hosts": tuple(options.get("--host", [])),
        "read": tuple(options.get("--read", [])),
        "write": tuple(options.get("--write", [])),
        "secrets": secrets,
    }
    if "--timeout" in options:
        text = options["--timeout"][0]
        if not text.isascii() or not text.isdecimal():
            raise ConnectorsCommandError("--timeout takes a whole number of seconds")
        fields["timeout_secs"] = int(text)
    try:
        server = McpServerConfig.model_validate(fields)
        if server.command is not None and server.command[0].rsplit("/", 1)[-1] in _CONTAINERS:
            raise ConnectorsCommandError(
                "a container launcher (docker or podman) is not supported yet: no registry host "
                "has been chosen for it"
            )
        _with_block(home, name, server)
    except ValidationError as error:
        raise ConnectorsCommandError(_problems(error)) from None
    except ConfigError as error:
        raise ConnectorsCommandError(str(error)) from None
    return server


def _problems(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(map(str, e['loc']))}: {escape_for_display(e['msg'])}" for e in error.errors()
    )


def _with_block(home: Path, name: str, server: McpServerConfig) -> str:
    """The config text with `[connectors.mcp.<name>]` added, checked whole before it is used."""
    try:
        document = tomlkit.parse(read_config(home) or f'model = "{DEFAULT_MODEL}"\n')
        block = tomlkit.table()
        if server.command is not None:
            block["command"] = list(server.command)
        if server.url is not None:
            block["url"] = server.url
        block["enabled"] = server.enabled
        if server.oauth is not None:
            block["oauth"] = server.oauth
            block["scopes"] = list(server.scopes)
        for key in ("hosts", "read", "write"):
            if getattr(server, key):
                block[key] = list(getattr(server, key))
        if server.secrets:
            block["secrets"] = dict(server.secrets)
        if server.timeout_secs != McpServerConfig.model_fields["timeout_secs"].default:
            block["timeout_secs"] = server.timeout_secs
        if server.elicitation != "refuse":
            block["elicitation"] = server.elicitation
        _mcp_table(document)[name] = block
        text = tomlkit.dumps(document)
        parse_config(text)
    except TOMLKitError, AttributeError, TypeError, KeyError:
        raise HomeError(
            f"{home / CONFIG_NAME} was left as it was: the change cannot be made safely"
        ) from None
    return text


def _mcp_table(document: tomlkit.TOMLDocument) -> MutableMapping[str, object]:
    connectors = cast(
        "MutableMapping[str, object]",
        document.setdefault("connectors", tomlkit.table(is_super_table=True)),
    )
    return cast(
        "MutableMapping[str, object]",
        connectors.setdefault("mcp", tomlkit.table(is_super_table=True)),
    )


def _state_folder(home: Path, name: str) -> Path:
    return connector_state_folder(home, name)


def _fetch_specs(server: McpServerConfig) -> tuple[str, ...]:
    """The pinned packages a launcher command would download; none for any other command."""
    if server.command is None:
        return ()
    program = server.command[0].rsplit("/", 1)[-1]
    if program not in _LAUNCHERS:
        return ()
    args = list(server.command[1:])
    if (sub := _SUBCOMMANDS.get(program)) is not None:
        if args[:1] != [sub]:
            return ()
        args = args[1:]
    specs: list[str] = []
    skip = False
    for index, arg in enumerate(args):
        if skip:
            skip = False
        elif not arg.startswith("-"):
            if not specs:
                specs.append(arg)
        else:
            option, equals, value = arg.partition("=")
            if option in _PACKAGE_OPTIONS:
                if equals:
                    specs.append(value)
                elif index + 1 < len(args):
                    specs.append(args[index + 1])
                    skip = True
    return tuple(dict.fromkeys(specs))


def _registry_hosts(spec: str) -> tuple[str, ...]:
    return _PYTHON_HOSTS if "==" in spec else _NPM_HOSTS


def _describe(name: str, server: McpServerConfig, state: Path, specs: Sequence[str]) -> list[str]:
    shown = escape_for_display
    lines = [f"Adding the connector {name} means:"]
    if server.command is not None:
        lines.append("  It will run this program: " + " ".join(map(shown, server.command)))
        lines.append("  It runs inside the sandbox, never outside it.")
    else:
        lines.append(f"  It is a remote server at {shown(server.url or '')}.")
        lines.append(
            "  The arguments the model chooses for its tools are sent to "
            f"{shown(_reach(server)[0])}."
        )
    folders_write = [str(state), *server.write]
    lines.append("  It can read: " + ", ".join(map(shown, [*folders_write, *server.read])))
    lines.append("  It can write: " + ", ".join(map(shown, folders_write)))
    lines.append("  Hosts it may reach: " + (", ".join(map(shown, _reach(server))) or "none"))
    lines.append("  Secrets it will receive (names only): " + (", ".join(server.secrets) or "none"))
    lines.append("  The text of its results is sent to your model provider.")
    for spec in specs:
        lines.append(
            f"  Now, once, inside the sandbox, {shown(spec)} is fetched from "
            + " and ".join(_registry_hosts(spec))
            + "; its later starts need no network for that."
        )
    lines.append("  It starts off: it does nothing until you enable it.")
    return lines


def _ask_value(env: Env, name: str) -> Secret:
    for _ in range(TRIES):
        text = env.ask_secret(f"Value for {name} (what you type is hidden): ").strip()
        try:
            return Secret(text)
        except SecretError as error:
            env.err(f"That value can't be used: {error}.")
    raise ConnectorsCommandError("no usable value was given, so nothing was changed")


def _save_secrets(env: Env, config: Config, values: dict[str, Secret]) -> None:
    store = secret_store(env, config)
    for name, secret in values.items():
        try:
            saved = store.save(name, secret)
        except SecretError as error:
            raise ConnectorsCommandError(f"{name} could not be saved: {error}") from None
        if not saved:
            raise ConnectorsCommandError(
                f"this machine has no keychain to keep {name} in, so nothing was added"
            )


def _fetch(env: Env, state: Path, spec: str) -> None:
    """Downloads one pinned package inside the sandbox, with only its registry host allowed."""
    if "==" in spec:
        command = f"uvx --from {shlex.quote(spec)} python -c pass"
    else:
        command = f"npm exec --yes --package={shlex.quote(spec)} -c true"
    real_home = os.path.realpath(env.user_home)
    scratch = tempfile.mkdtemp(prefix="agentos-fetch-")
    try:
        for sub in ("home", "tmp"):
            os.mkdir(f"{scratch}/{sub}", 0o700)
        path = env.environ.get("PATH", "/usr/bin:/bin")
        request = RunRequest(
            id=uuid.uuid7().hex,
            command=command,
            cwd=str(state),
            env={
                "PATH": path,
                "HOME": f"{scratch}/home",
                "LANG": "C.UTF-8",
                "TMPDIR": f"{scratch}/tmp",
                "npm_config_cache": f"{state}/cache",
                "npm_config_ignore_scripts": "true",
                "UV_CACHE_DIR": f"{state}/cache",
            },
            config={
                "filesystem": {
                    "denyRead": [real_home],
                    "allowRead": [str(state), scratch],
                    "allowWrite": [str(state), scratch],
                    "denyWrite": [],
                },
                "network": {"allowedDomains": list(_registry_hosts(spec))},
            },
        )
        report = asyncio.run(_run_fetch(env, path, request))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if report.timed_out or report.code != 0:
        raise ConnectorsCommandError(
            f"fetching {escape_for_display(spec)} failed, so nothing was added"
        )


async def _run_fetch(env: Env, path: str, request: RunRequest):  # noqa: ANN202
    command = env.runner_command
    if command is None:
        node = shutil.which("node", path=path)
        if node is None:
            raise ConnectorsCommandError("node was not found, so nothing was fetched or added")
        command = [node, str(_RUNNER_SCRIPT)]
    runner = RunnerClient(command, {"PATH": path, "HOME": os.path.realpath(env.user_home)})

    async def refuse(_host: str, _port: int | None) -> bool:
        return False

    try:
        await runner.check()
        return await runner.run(request, timeout=FETCH_SECS, on_domain=refuse)
    except RunnerError as error:
        raise ConnectorsCommandError(f"the sandbox could not run the fetch: {error}") from None


# enable, disable, remove, secret


def _find(home: Path, name: str) -> tuple[Config, McpServerConfig]:
    config = _config(home)
    server = config.connectors.mcp.get(name)
    if server is None:
        raise ConnectorsCommandError(f"there is no connector called {escape_for_display(name)}")
    return config, server


def _edit(home: Path, name: str, change: Literal["on", "off", "remove"]) -> str:
    """The config text with one connector turned on or off or taken out, checked before use."""
    try:
        document = tomlkit.parse(read_config(home) or "")
        table = _mcp_table(document)
        if change == "remove":
            del table[name]
        else:
            cast("MutableMapping[str, object]", table[name])["enabled"] = change == "on"
        text = tomlkit.dumps(document)
        parse_config(text)
    except TOMLKitError, ConfigError, AttributeError, TypeError, KeyError:
        raise HomeError(
            f"{home / CONFIG_NAME} was left as it was: the change cannot be made safely"
        ) from None
    return text


def _save(home: Path, name: str, text: str) -> None:
    """Writes the config with only this connector's table changed."""
    _replace(home, read_config(home) or "", text, ("connectors", "mcp", name))


def _switch(env: Env, name: str, *, on: bool) -> int:
    home = open_home(env)
    _, server = _find(home, name)
    if server.enabled == on:
        env.out(f"{name} is already {'on' if on else 'off'}")
        return 0
    text = _edit(home, name, "on" if on else "off")
    kind = "connector_enabled" if on else "connector_disabled"
    with closing(SqliteAuditLog(home / DATABASE_NAME, Redactor([]))) as audit:
        _audited(audit, kind, {"connector": name}, lambda: _save(home, name, text))
    env.out(f"{name} is now {'on' if on else 'off'}")
    return 0


def _off_all(env: Env) -> int:
    """The kill switch for the config: every connector that is on is turned off."""
    home = open_home(env)
    names = [n for n, server in _config(home).connectors.mcp.items() if server.enabled]
    if not names:
        env.out("no connector is on")
        return 0

    def change() -> None:
        for name in names:
            _save(home, name, _edit(home, name, "off"))

    with closing(SqliteAuditLog(home / DATABASE_NAME, Redactor([]))) as audit:
        _audited(audit, "connector_all_off", {"connectors": list[JsonValue](names)}, change)
    env.out(
        f"turned off: {', '.join(names)} (a chat that is open keeps them until /connectors stop)"
    )
    return 0


def _remove(env: Env, name: str) -> int:
    if not env.interactive:
        raise ConnectorsCommandError("this needs a terminal to ask you, so nothing was removed")
    home = open_home(env)
    config, server = _find(home, name)
    others = {s for n, one in config.connectors.mcp.items() if n != name for s in one.secrets}
    mine = sorted(set(server.secrets) - others)
    env.out(
        f"Removing {name} deletes its secrets from the keychain ({', '.join(mine) or 'none'}) and "
        "the tools you confirmed. Its audit records stay."
    )
    if env.ask(f"Remove {name}? [y/N] ").strip().lower() not in _YES:
        env.out("nothing was removed")
        return 1
    text = _edit(home, name, "remove")
    with closing(SqliteAuditLog(home / DATABASE_NAME, Redactor([]))) as audit:

        def change() -> None:
            store = SqliteConnectorStore(home / DATABASE_NAME, SystemClock(), UserId.local(), audit)
            try:
                store.forget(name)
            except ConnectorStoreError as error:
                raise ConnectorsCommandError(f"{error}, so nothing was removed") from None
            finally:
                store.close()
            _delete_secrets(env, mine)
            _save(home, name, text)

        _audited(
            audit,
            "connector_removed",
            {"connector": name, "secrets": list[JsonValue](mine)},
            change,
        )
    env.out(f"removed {name}; its folder {_state_folder(home, name)} was left in place")
    return 0


def _delete_secrets(env: Env, names: Sequence[str]) -> None:
    for name in names:
        # a value that is not in the keychain (it came from the environment) has nothing to delete
        with suppress(Exception):
            env.keychain.delete_password("agentos", name)


def _secret(env: Env, name: str, which: str | None) -> int:
    if not env.interactive:
        raise ConnectorsCommandError("this needs a terminal to ask you, so nothing was changed")
    home = open_home(env)
    config, server = _find(home, name)
    names = [which] if which is not None else list(server.secrets)
    if not names or any(n not in server.secrets for n in names):
        raise ConnectorsCommandError(
            f"{name} has no such secret; its secrets are: " + (", ".join(server.secrets) or "none")
        )
    values = {n: _ask_value(env, n) for n in names}
    with closing(SqliteAuditLog(home / DATABASE_NAME, Redactor([]))) as audit:
        _audited(
            audit,
            "connector_secret_set",
            {"connector": name, "secrets": list[JsonValue](names)},
            lambda: _save_secrets(env, config, values),
        )
    env.out(f"saved {', '.join(names)} in the keychain")
    return 0


def _audited(audit: AuditLog, kind: str, detail: JsonObject, change: Callable[[], None]) -> None:
    """Writes the event first, so a change that cannot be audited is not made."""
    _append(audit, kind, "ok", detail)
    try:
        change()
    except Exception:
        with suppress(Exception):
            _append(audit, kind, "error", detail)
        raise


def _append(audit: AuditLog, kind: str, outcome: Outcome, detail: JsonObject) -> None:
    clock = SystemClock()
    audit.append(
        AuditEvent(
            id=uuid.uuid7(),
            at=clock.now(),
            user=UserId.local(),
            task=None,
            actor=ACTOR,
            kind=kind,
            outcome=outcome,
            detail=detail,
        )
    )
