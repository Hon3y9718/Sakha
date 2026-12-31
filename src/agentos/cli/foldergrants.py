"""Asking the user which folders AgentOS may use: at chat start, and when a call needs one."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from textual.app import App

from agentos.cli.defaultreads import reset_default_reads
from agentos.cli.grantscreen import CANCEL, NO, GrantScreen
from agentos.core.approval import GrantAnswer, GrantRequest
from agentos.core.escape import escape_for_display
from agentos.core.grants import Grant, Mode, refusal
from agentos.core.tools import ToolError
from agentos.store.grants import GrantError, GrantStore
from agentos.tools.folders import AllowedFolders

CHANNEL = "cli"
TRUST_QUESTION = (
    "Trust this folder? AgentOS will read and edit files here and run commands in the sandbox here."
)
START_CHOICES = (
    ("always", "Yes, always"),
    ("session", "Yes, this session"),
    ("read", "Read only"),
    (NO, "No (esc)"),
)
_DECLINED = (
    "Not trusted. Every file and shell call is refused until you allow a folder with /folders."
)


def _parts(path: str) -> tuple[str, ...]:
    return tuple(part for part in path.split("/") if part)


class FolderAccess:
    """Applies the user's folder answers: saves or holds a grant, audits it, widens the folders."""

    def __init__(self, store: GrantStore, folders: AllowedFolders) -> None:
        self._store = store
        self._folders = folders

    def grant(self, path: str, mode: Mode, *, save: bool) -> str | None:
        """Allows the folder from now on; why it could not be, or None."""
        try:
            if save:
                self._store.add(Path(path), mode, CHANNEL)
            else:
                self._store.hold(Path(path), mode, CHANNEL)
            self._folders.add(Path(path), mode)
        except (GrantError, ToolError) as error:
            return str(error)
        return None

    def deny(self, path: str, mode: Mode) -> None:
        """Records the user's no; nothing is granted."""
        self._store.deny(Path(path), mode, CHANNEL)

    def mode_of(self, path: str) -> Mode | None:
        """How far the folder is allowed now, or None if it is not."""
        if path in self._folders.write_paths:
            return "write"
        return "read" if path in self._folders.paths else None

    def restore(self, path: str, before: Mode | None) -> None:
        """Puts a folder back to how far it was allowed before a one-call grant."""
        if before is None:
            self._folders.remove(Path(path))
        else:
            self._folders.add(Path(path), before)

    def covers(self, path: str) -> bool:
        """Whether the folder is inside one that is allowed."""
        return any(path == known or path.startswith(known + "/") for known in self._folders.paths)

    def answer_start(self, path: str, choice: str) -> str:
        """Applies the answer to the trust question and says what happened."""
        saved = choice in ("always", "read")
        mode: Mode = "read" if choice == "read" else "write"
        if choice in (NO, CANCEL):
            self.deny(path, "write")
            return _DECLINED
        problem = self.grant(path, mode, save=saved)
        if problem is not None:
            return problem
        kind = {"always": "saved", "session": "this session only", "read": "read only, saved"}
        return f"Trusted {escape_for_display(path)} ({kind[choice]})."


def never_trusted(path: str, *, user_home: Path, agentos_home: Path) -> str | None:
    """Why this folder may never be granted (the home folder, for one), or None."""
    return refusal(
        _parts(path),
        home=_parts(os.path.realpath(user_home)),
        agentos_home=_parts(os.path.realpath(agentos_home)),
    )


class TerminalGrantAsker:
    """A `GrantAsker` that asks in a dialog on the running app; only the keyboard can answer."""

    def __init__(self, app: App[None], access: FolderAccess) -> None:
        self._app = app
        self._access = access
        self._lock = asyncio.Lock()
        self._before: dict[GrantRequest, Mode | None] = {}

    async def ask(self, request: GrantRequest) -> GrantAnswer:
        """Asks the user. With no app running there is nobody to ask, and the answer is no."""
        if not self._app.is_running:
            return GrantAnswer.NO
        needed: Mode = "write" if request.write else "read"
        async with self._lock:
            choice = await self._choose(request)
        if choice == CANCEL:
            return GrantAnswer.CANCELLED
        answers: dict[str, tuple[GrantAnswer, Mode, bool]] = {
            "read": (GrantAnswer.READ_ONLY, "read", True),
            "write": (GrantAnswer.READ_WRITE, "write", True),
            "once": (GrantAnswer.ONCE, needed, False),
        }
        if choice not in answers:
            self._access.deny(request.path, needed)
            return GrantAnswer.NO
        answer, mode, save = answers[choice]
        before = self._access.mode_of(request.path)
        if (problem := self._access.grant(request.path, mode, save=save)) is not None:
            self._app.notify(problem, severity="error")
            return GrantAnswer.NO
        if answer is GrantAnswer.ONCE:
            self._before[request] = before
        return answer

    def release(self, request: GrantRequest) -> None:
        """Takes a one-call grant back."""
        if request in self._before:
            self._access.restore(request.path, self._before.pop(request))

    async def _choose(self, request: GrantRequest) -> str:
        choices = [] if request.write else [("read", "Read only")]
        choices += [("write", "Read and write"), ("once", "Once"), (NO, "No (esc)")]
        shown = escape_for_display(request.path)
        question = f"Allow writing in {shown}?" if request.write else f"Allow {shown}?"
        screen = GrantScreen("Folder access", question, choices)
        answered: asyncio.Future[str] = asyncio.get_running_loop().create_future()

        def done(choice: str | None) -> None:
            if choice is not None and not answered.done():
                answered.set_result(choice)

        self._app.push_screen(screen, done)
        try:
            return await answered
        finally:
            if self._app.is_running and self._app.screen is screen:
                self._app.pop_screen()  # the task was cancelled while the dialog was up


FOLDERS_USAGE = (
    "usage: folders [add PATH [--read] | remove PATH | reset]  "
    "(add is read and write unless --read; reset offers the default read folders again)"
)


def usage_reason(words: Sequence[str]) -> str | None:
    """The one line saying why the words are not a folders command; None if their shape is right."""
    match list(words):
        case [] | ["remove", _] | ["reset"]:
            return None
        case ["add", *rest] if _add_arguments(rest) is not None:
            return None
        case ["add", *_]:
            return "folders add needs PATH (and --read, if given, after it)"
        case ["remove", *_]:
            return "folders remove needs one PATH"
        case ["reset", *_]:
            return "folders reset takes nothing after it"
        case _:
            return f"unknown action for folders: {words[0]}"


_MODE_WORDS = {"read": "read only", "write": "read and write"}
_CONFIG_NOTE = "is in [files] allowed in config.toml; edit that file to remove it"


def _source(grant: Grant) -> str:
    """Who allowed a saved folder (workspace, default, or you with the day), as a line prefix."""
    if grant.channel in ("workspace", "default"):
        return f"{grant.channel}  "
    return f"you {datetime.fromtimestamp(grant.given_at.millis / 1000, UTC).date()}  "


class FolderCommand:
    """List, add and remove folders: the one set of functions behind `agentos folders` and /folders.

    Typing the command is the user's own answer, so nothing is asked again. `live` is the running
    chat's folders (None outside a chat); changes there take effect on the next call.
    """

    def __init__(
        self,
        store: GrantStore,
        *,
        home: Path,
        user_home: Path,
        cwd: Path,
        configured: Sequence[str],
        live: AllowedFolders | None,
    ) -> None:
        self._store = store
        self._home = home
        self._user_home = user_home
        self._cwd = cwd
        self._live = live
        self._configured = tuple(os.path.realpath(self._absolute(name)) for name in configured)

    def run(self, words: Sequence[str]) -> tuple[bool, list[str]]:
        """Does what the words say; gives whether it worked and the lines to show."""
        match list(words):
            case []:
                return True, self.lines()
            case ["add", *rest] if (parsed := _add_arguments(rest)) is not None:
                return self.add(self._absolute(parsed[0]), parsed[1])
            case ["remove", path]:
                return self.remove(self._absolute(path))
            case ["reset"]:
                return self.reset()
            case _:
                return False, [FOLDERS_USAGE]

    def lines(self) -> list[str]:
        """Each allowed folder with how far it is allowed and where that came from."""
        found: dict[str, tuple[str, str, str]] = {
            path: ("write", "config.toml [files] allowed", "") for path in self._configured
        }
        for grant in self._store.load()[0]:
            found[grant.path] = (grant.mode, "saved", _source(grant))
        if self._live is not None:
            for path in self._live.paths:
                if path not in found:
                    mode = "write" if path in self._live.write_paths else "read"
                    found[path] = (mode, "this session only", "")
        if not found:
            return ["No folder is allowed. Add one with /folders or `agentos folders add PATH`."]
        return [
            f"{origin}{escape_for_display(path)}  {_MODE_WORDS[mode]}  {source}"
            for path, (mode, source, origin) in found.items()
        ]

    def add(self, path: Path, mode: Mode) -> tuple[bool, list[str]]:
        """Saves the folder as allowed, and widens the running chat's folders."""
        if os.path.realpath(path) in self._configured:
            shown = escape_for_display(os.path.realpath(path))
            return True, [f"{shown} is already allowed for reading and writing in config.toml."]
        try:
            grant = self._store.add(path, mode, CHANNEL)
            if self._live is not None:
                self._live.add(Path(grant.path), mode)
        except (GrantError, ToolError) as error:
            return False, [str(error)]
        return True, [f"Allowed {escape_for_display(grant.path)} ({_MODE_WORDS[mode]}, saved)."]

    def remove(self, path: Path) -> tuple[bool, list[str]]:
        """Deletes the saved grant, and stops the running chat using the folder at once."""
        real = os.path.realpath(path)
        shown = escape_for_display(real)
        saved = self._store.remove(path, CHANNEL)
        if real in self._configured and not saved:
            return False, [f"{shown} {_CONFIG_NOTE}."]
        stopped = False
        if self._live is not None and real not in self._configured:
            mode: Mode = "write" if real in self._live.write_paths else "read"
            stopped = self._live.remove(Path(real))
            if stopped and not saved:
                self._store.release(real, mode, CHANNEL)
        if not saved and not stopped:
            return False, [f"{shown} is not an allowed folder."]
        return True, [f"Removed {shown}."]

    def reset(self) -> tuple[bool, list[str]]:
        """Grants read again on the default folders that are missing; others stay as they are."""
        added, problems = reset_default_reads(self._store, self._home, self._user_home)
        if problems:
            return False, problems
        for grant in added:
            if self._live is not None:
                self._live.add(Path(grant.path), "read")
        if not added:
            return True, ["Every default folder is already allowed or missing."]
        return True, [
            f"Allowed {escape_for_display(grant.path)} (read only, default)." for grant in added
        ]

    def _absolute(self, text: str) -> Path:
        if text == "~" or text.startswith("~/"):
            return self._user_home / text[2:]
        return self._cwd / text


def _add_arguments(words: Sequence[str]) -> tuple[str, Mode] | None:
    """The path and mode from what follows `add`, or None if it is not one path and maybe --read."""
    paths = [word for word in words if word != "--read"]
    if len(paths) != 1 or len(words) - len(paths) > 1:
        return None
    return paths[0], "read" if "--read" in words else "write"


def suggested_places(
    access: FolderAccess, *, cwd: Path, user_home: Path, agentos_home: Path
) -> list[tuple[str, str]]:
    """The (label, real path) of places worth offering: not already allowed, never a refused one."""
    candidates = [(name, user_home / name) for name in ("Desktop", "Documents", "Downloads")]
    candidates.append(("This folder", cwd))
    offered: list[tuple[str, str]] = []
    for label, path in candidates:
        real = os.path.realpath(path)
        if (
            os.path.isdir(real)
            and not access.covers(real)
            and never_trusted(real, user_home=user_home, agentos_home=agentos_home) is None
            and real not in [place for _, place in offered]
        ):
            offered.append((label, real))
    return offered
