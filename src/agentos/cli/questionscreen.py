"""A server's question in the chat: shown as the server's own words, answered from the keyboard."""

from __future__ import annotations

import asyncio
import webbrowser
from collections.abc import Callable
from typing import ClassVar

from textual.app import App
from textual.binding import Binding, BindingType

from agentos.cli.grantscreen import CANCEL, NO, GrantScreen
from agentos.core.approval import QuestionAnswer, QuestionReply, UserCancelled, UserChannel
from agentos.core.elicitation import FormQuestion, Question
from agentos.core.escape import escape_for_display

ESC = "esc"
_YES = "yes"
_ALWAYS = "always"


class QuestionScreen(GrantScreen):
    """The grant dialog, except that Esc cancels the question instead of saying No."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", f"answer('{ESC}')", priority=True)]


def _choices(question: Question) -> list[tuple[str, str]]:
    if isinstance(question, FormQuestion) and question.choices:
        picks = [
            (f"{_YES}:{i}", f"Yes: {escape_for_display(c)}") for i, c in enumerate(question.choices)
        ]
        picks += [
            (f"{_ALWAYS}:{i}", f"Always yes: {escape_for_display(c)}")
            for i, c in enumerate(question.choices)
        ]
    else:
        picks = [(_YES, "Yes"), (_ALWAYS, "Always yes")]
    return [*picks, (NO, "No (Esc cancels)")]


def _words(server: str, question: Question) -> str:
    who = escape_for_display(server)
    if isinstance(question, FormQuestion):
        return f"{who} asks: {question.message}"
    return (
        f"{who} wants to open: {question.url}\nSite: {escape_for_display(question.host)}\n"
        f"{question.message}"
    )


class TerminalQuestionAsker:
    """A `QuestionAsker` that asks in a dialog on the running app; only the keyboard can answer."""

    def __init__(self, app: App[None], opener: Callable[[str], object] = webbrowser.open) -> None:
        self._app = app
        self._opener = opener
        self._lock = asyncio.Lock()

    def open_address(self, url: str) -> None:
        """Opens the address in the user's browser; nothing is filled in."""
        self._opener(url)

    async def ask(self, server: str, question: Question) -> QuestionAnswer:
        """Asks the user. With no app running there is nobody to ask, and the answer is cancel."""
        if not self._app.is_running:
            return QuestionAnswer(QuestionReply.CANCEL, UserChannel.CLI)
        async with self._lock:
            chosen = await self._choose(server, question)
        if chosen == CANCEL:
            raise UserCancelled  # Ctrl+C ends the task, as in the other dialogs
        name, _, index = chosen.partition(":")
        choice = (
            question.choices[int(index)] if index and isinstance(question, FormQuestion) else None
        )
        if name in (_YES, _ALWAYS) and not isinstance(question, FormQuestion):
            self.open_address(question.url)
        replies = {
            _YES: QuestionReply.YES,
            _ALWAYS: QuestionReply.ALWAYS,
            NO: QuestionReply.NO,
        }
        return QuestionAnswer(replies.get(name, QuestionReply.CANCEL), UserChannel.CLI, choice)

    async def _choose(self, server: str, question: Question) -> str:
        screen = QuestionScreen("A question", _words(server, question), _choices(question))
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
