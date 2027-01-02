"""`sakha uninstall`: lists what Sakha keeps, then removes it after the typed word."""

from __future__ import annotations

import contextlib
import errno
import os
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from keyring.errors import NoKeyringError, PasswordDeleteError

from sakha.cli import daemon
from sakha.cli.home import CONFIG_NAME, DATABASE_NAME, HomeError, read_config, resolve_home
from sakha.cli.remote import ENTRY as REMOTE_ENTRY
from sakha.cli.remote import SERVICE as REMOTE_SERVICE
from sakha.cli.secrets import SERVICE
from sakha.cli.startup import Env
from sakha.cli.usage import UsageError
from sakha.core.config import ConfigError, default_secret_name, parse_config
from sakha.core.escape import escape_for_display
from sakha.core.models import Provider

WORD = "uninstall"
CONNECTORS_FOLDER = ".sakha-connectors"
_NOT_TOUCHED = (
    "Not touched: the git clone of Sakha and its .venv are yours, and so is any .env file."
)


class UninstallError(Exception):
    """A step could not be done; the message says which and why."""


@dataclass(frozen=True)
class _Plan:
    home: Path
    connectors: Path
    keychain: tuple[tuple[str, str], ...]
    server: daemon.ServerInfo | None
    uv_tool: bool
    other_command: str | None


def _options(words: Sequence[str]) -> tuple[bool, Path | None, bool]:
    """`--yes`, `--keep-audit PATH` and `--complete-removal`, each at most once.

    Raises `UsageError` otherwise.
    """
    yes = False
    complete = False
    keep: Path | None = None
    index = 0
    while index < len(words):
        word = words[index]
        if word == "--yes":
            if yes:
                raise UsageError("uninstall", "--yes was given twice")
            yes = True
        elif word == "--complete-removal":
            if complete:
                raise UsageError("uninstall", "--complete-removal was given twice")
            complete = True
        elif word == "--keep-audit":
            if keep is not None:
                raise UsageError("uninstall", "--keep-audit was given twice")
            index += 1
            if index == len(words) or not words[index] or words[index].startswith("-"):
                raise UsageError("uninstall", "--keep-audit needs a PATH")
            keep = Path(words[index]).expanduser()
        elif word.startswith("-"):
            raise UsageError("uninstall", f"unknown option for uninstall: {word}")
        else:
            raise UsageError("uninstall", "uninstall takes only --yes or --keep-audit PATH")
        index += 1
    return yes, keep, complete


def _check_home(home: Path, user_home: Path) -> None:
    """Refuses a folder that is not clearly Sakha's own."""
    if home.is_symlink():
        raise UninstallError(f"{home} is a link; refusing to delete through it")
    if home.exists() and not home.is_dir():
        raise UninstallError(f"{home} is not a folder")
    real = home.resolve()
    mine = user_home.resolve()
    if real == Path(real.anchor) or real == mine or real in mine.parents:
        raise UninstallError(f"{home} is your own home folder or holds it; refusing")
    own_files = (home / CONFIG_NAME).is_file() or (home / DATABASE_NAME).is_file()
    if home.exists() and home.name != ".sakha" and not own_files:
        raise UninstallError(f"{home} does not look like a Sakha folder; refusing")


def _keychain_names(home: Path) -> tuple[tuple[str, str], ...]:
    """The keychain entries Sakha can name: the keychain itself cannot be listed."""
    names = {default_secret_name(provider) for provider in Provider}
    try:
        text = read_config(home)
        config = parse_config(text) if text is not None else None
    except HomeError, ConfigError:
        config = None  # an unreadable config leaves only the default names
    if config is not None:
        names.update(config.secrets.values())
        for server in config.connectors.mcp.values():
            names.update(server.secrets)
    entries = [(SERVICE, name) for name in sorted(names)]
    return (*entries, (REMOTE_SERVICE, REMOTE_ENTRY))


def _is_uv_tool(prefix: str, env: Env) -> bool:
    """True when Sakha runs from the environment `uv tool install` made for it."""
    chosen = env.environ.get("UV_TOOL_DIR")
    if chosen:
        tools = Path(chosen)
    else:
        data = env.environ.get("XDG_DATA_HOME")
        tools = (Path(data) if data else env.user_home / ".local" / "share") / "uv" / "tools"
    return Path(prefix).resolve().is_relative_to((tools / "sakha").resolve())


_OTHER_WAYS = (
    (("pipx", "venvs", "sakha"), "pipx uninstall sakha"),
    (("Cellar", "sakha"), "brew uninstall sakha"),
)


def other_remove_command(prefix: str) -> str | None:
    """The remove command for pipx or Homebrew, from the install path."""
    parts = Path(prefix).resolve().parts
    for marks, command in _OTHER_WAYS:
        if any(parts[i : i + len(marks)] == marks for i in range(len(parts))):
            return command
    return None


def _measure(root: Path) -> tuple[int, int]:
    """The bytes and the number of files under `root`, counting links but never following them."""
    size = files = 0
    for folder, _dirs, names in os.walk(root, followlinks=False):
        for name in names:
            files += 1
            with contextlib.suppress(OSError):
                size += os.lstat(os.path.join(folder, name)).st_size
    return size, files


def _size_text(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{size} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    raise AssertionError("unreachable")


def _delete_tree(root: Path) -> list[Path]:
    """Deletes `root` and all in it, never following a link; a `.env` file is left in place.

    Returns the `.env` files that were kept (their folders stay too).
    """
    kept: list[Path] = []

    def fail(error: OSError) -> None:
        raise error

    def remove_folder(path: str) -> None:
        try:
            os.rmdir(path)
        except OSError as error:
            if not (error.errno == errno.ENOTEMPTY and kept):
                raise

    try:
        if os.path.islink(root):
            os.unlink(root)
            return kept
        for folder, dirs, names in os.walk(root, topdown=False, followlinks=False, onerror=fail):
            for name in names:
                path = os.path.join(folder, name)
                if name == ".env":
                    kept.append(Path(path))
                else:
                    os.unlink(path)
            for name in dirs:
                path = os.path.join(folder, name)
                if os.path.islink(path):
                    os.unlink(path)
                else:
                    remove_folder(path)
        remove_folder(str(root))
    except OSError as error:
        raise UninstallError(f"cannot delete {error.filename or root}: {error.strerror}") from None
    return kept


def _run_uv(command: Sequence[str]) -> int:
    try:
        return subprocess.run(list(command), check=False).returncode
    except OSError:
        return 127


def _inside(path: Path, folder: Path) -> bool:
    return path.resolve().is_relative_to(folder.resolve())


def _keep_audit(database: Path, target: Path) -> None:
    """Copies the audit records to a new private file; never replaces a file or follows a link."""
    try:
        os.close(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
    except FileExistsError:
        raise UninstallError(f"{target} already exists and was not replaced") from None
    except OSError as error:
        raise UninstallError(f"cannot write {target}: {error.strerror}") from None
    source = sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)
    copy = sqlite3.connect(target)
    try:
        source.backup(copy)
    except sqlite3.Error:
        target.unlink()
        raise UninstallError(f"cannot copy the audit records to {target}") from None
    finally:
        source.close()
        copy.close()


def _delete_keychain(env: Env, entries: Sequence[tuple[str, str]]) -> None:
    for service, name in entries:
        try:
            env.keychain.delete_password(service, name)
        except PasswordDeleteError:
            continue  # it was never there
        except NoKeyringError:
            return  # no keychain on this machine, so nothing of ours is in it
        except Exception:  # noqa: BLE001 - the backend's own text is not shown, it may be anything
            raise UninstallError(f"keychain entry {service}/{name} could not be deleted") from None


def _list(env: Env, plan: _Plan) -> None:
    env.out("sakha uninstall will delete:")
    for label, path in (("Sakha home", plan.home), ("connector state", plan.connectors)):
        if os.path.lexists(path):
            size, files = _measure(path)
            env.out(f"  {label}: {path} ({_size_text(size)} in {files} files)")
        else:
            env.out(f"  {label}: {path} (not there)")
    names = ", ".join(f"{service}/{name}" for service, name in plan.keychain)
    env.out(f"  keychain entries (names only, if present): {names}")
    if plan.server:
        info = plan.server
        env.out(f"  the running server: process {info.pid} on {info.address}:{info.port}")
    if plan.uv_tool:
        env.out("  the program: removed with `uv tool uninstall sakha`")
        env.out(
            "  if it was installed through the npm launcher, also run "
            "`npm uninstall -g @sakha-ai/sakha`"
        )
    elif plan.other_command:
        env.out(f"  the program: left where it is; remove it yourself with `{plan.other_command}`")
    else:
        env.out(
            "  the program: not installed as a uv tool, so it is left where it is; "
            "it cannot tell how Sakha was installed, so remove it the way you added it"
        )
    env.out(_NOT_TOUCHED)


def _check_keep(keep: Path, home: Path, connectors: Path) -> None:
    if _inside(keep.parent, home) or _inside(keep.parent, connectors):
        raise UninstallError(f"{keep} is in a folder that is about to be deleted")
    if os.path.lexists(keep):
        raise UninstallError(f"{keep} already exists and would not be replaced")


def run_uninstall(
    env: Env,
    words: Sequence[str],
    *,
    stop: Callable[[Path], daemon.ServerInfo | None] = daemon.stop,
    run_uv: Callable[[Sequence[str]], int] | None = None,
    prefix: str = sys.prefix,
) -> int:
    """`sakha uninstall [--yes] [--keep-audit PATH]`; returns the exit code."""
    yes, keep, complete = _options(words)
    if complete:
        raise NotImplementedError
    home = resolve_home(env.environ, env.user_home)
    connectors = home.parent / CONNECTORS_FOLDER
    try:
        _check_home(home, env.user_home)
        if keep is not None:
            _check_keep(keep, home, connectors)
        server = daemon.running(home)
    except (UninstallError, daemon.DaemonError) as error:
        env.err(escape_for_display(str(error)))
        return 2
    plan = _Plan(
        home,
        connectors,
        _keychain_names(home),
        server,
        _is_uv_tool(prefix, env),
        other_remove_command(prefix),
    )
    _list(env, plan)
    if not yes and not env.interactive:
        env.err("no terminal to ask in: nothing was deleted. Run it again with --yes to go on.")
        return 2
    has_audit = (home / DATABASE_NAME).is_file()
    if keep is None and not yes and has_audit:
        answer = env.ask("Keep a copy of the audit records first? File path, or Enter to skip: ")
        if answer.strip():
            keep = Path(answer.strip()).expanduser()
            try:
                _check_keep(keep, home, connectors)
            except UninstallError as error:
                env.err(escape_for_display(str(error)))
                return 2
    if not yes and env.ask(f"Type {WORD} to delete all of this: ").strip() != WORD:
        env.err("nothing was deleted")
        return 1
    try:
        _steps(env, plan, keep if has_audit else None, stop, run_uv or env.run_program or _run_uv)
    except (UninstallError, daemon.DaemonError) as error:
        env.err(f"stopped: {escape_for_display(str(error))}")
        return 1
    env.out("Sakha is uninstalled.")
    return 0


def _steps(
    env: Env,
    plan: _Plan,
    keep: Path | None,
    stop: Callable[[Path], daemon.ServerInfo | None],
    run_uv: Callable[[Sequence[str]], int],
) -> None:
    if stop(plan.home) is not None:
        env.out("stopped the server")
    if keep is not None:
        _keep_audit(plan.home / DATABASE_NAME, keep)
        env.out(f"kept a copy of the audit records at {keep}")
    for path in (plan.home, plan.connectors):
        if os.path.lexists(path):
            for left in _delete_tree(path):
                env.out(f"left {left} alone: Sakha never deletes a .env file")
            env.out(f"deleted {path}")
    _delete_keychain(env, plan.keychain)
    env.out("deleted the keychain entries Sakha could name")
    if not plan.uv_tool:
        env.out("Sakha was not installed as a uv tool, so the program was left")
    elif run_uv(["uv", "tool", "uninstall", "sakha"]) != 0:
        raise UninstallError("`uv tool uninstall sakha` failed; run it yourself to finish")
    else:
        env.out("removed the program")
