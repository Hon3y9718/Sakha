"""Asking the user which folders AgentOS may use: at chat start, and when a call needs one."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from pathlib import Path

from textual.app import App

from agentos.cli.grantscreen import CANCEL, NO, GrantScreen
from agentos.core.approval import GrantAnswer, GrantRequest
from agentos.core.escape import escape_for_display
from agentos.core.grants import Mode, refusal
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

    def __init__(
        self, store: GrantStore, folders: AllowedFolders, allowed: Callable[[], None]
    ) -> None:
        self._allowed = allowed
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
        self._allowed()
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
        screen = GrantScreen("Folder access", f"Allow {escape_for_display(request.path)}?", choices)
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
