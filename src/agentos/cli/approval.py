"""The approval dialog and the approver that puts it in front of the user."""

from __future__ import annotations

import asyncio
from typing import ClassVar

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from agentos.cli.theme import ACCENT
from agentos.core.approval import (
    ApprovalAnswer,
    ApprovalDecision,
    ApprovalRequest,
    UserChannel,
)
from agentos.core.escape import escape_for_display

MAX_COMMENT_CHARS = 500
type Outcome = tuple[ApprovalAnswer, str | None]
POINTER = "\N{HEAVY RIGHT-POINTING ANGLE QUOTATION MARK ORNAMENT} "
_LABELS = {"yes": "1. Yes", "no": "2. No, and tell AgentOS what to do differently (esc)"}


class ApprovalScreen(ModalScreen[Outcome]):
    """Shows exactly what will happen and takes the user's answer from the keyboard.

    The pointer starts on No, and Enter takes Yes only after the user moved the pointer there
    themselves, so a highlight that lands on Yes by accident can never approve.
    """

    DEFAULT_CSS = f"""
    ApprovalScreen {{ align: center bottom; background: ansi_default 0%; }}
    ApprovalScreen #dialog {{ width: 100%; height: auto; border: round {ACCENT}; padding: 0 2;
                              margin: 0 1 1 1; background: ansi_default; }}
    ApprovalScreen #title {{ color: {ACCENT}; text-style: bold; }}
    ApprovalScreen #action-scroll {{ height: auto; max-height: 14; background: ansi_default;
        scrollbar-size-vertical: 1; scrollbar-background: ansi_default;
        scrollbar-background-hover: ansi_default; scrollbar-background-active: ansi_default;
        scrollbar-color: ansi_bright_black; scrollbar-color-hover: ansi_default;
        scrollbar-color-active: ansi_default; }}
    ApprovalScreen #action {{ padding: 0 2; }}
    ApprovalScreen #question {{ text-style: bold; margin-top: 1; }}
    ApprovalScreen #choices {{ height: auto; background: ansi_default; border: none; padding: 0; }}
    ApprovalScreen #choices > .option-list--option-highlighted {{
        background: ansi_default; color: {ACCENT}; text-style: bold; }}
    ApprovalScreen #why {{ background: ansi_default; border: none; padding: 0; }}
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "deny", priority=True),
        Binding("ctrl+c", "cancel_task", priority=True),
        Binding("pageup", "scroll_action(-1)", priority=True),
        Binding("pagedown", "scroll_action(1)", priority=True),
    ]

    def __init__(self, request: ApprovalRequest, waiting: int = 0) -> None:
        super().__init__()
        self._request = request
        self._waiting = waiting
        self._armed = False  # set only by the user's own Up, Down or mouse press

    def compose(self) -> ComposeResult:
        request = self._request
        with Vertical(id="dialog"):
            yield Static(Text(escape_for_display(request.tool)), id="title")
            yield Static(Text(f"{escape_for_display(request.agent)} wants to:", style="dim"))
            scroll = VerticalScroll(id="action-scroll")
            scroll.can_focus = (
                False  # a click on the text must not take the keys away from the choices
            )
            with scroll:
                yield Static(Text(escape_for_display(request.summary)), id="action")
            yield Static(Text(f"Why it asks: {escape_for_display(request.reason)}", style="dim"))
            yield Static("", id="waiting")
            yield Static("Do you want to proceed?", id="question")
            yield OptionList(
                Option(_LABELS["yes"], id="yes"), Option(_LABELS["no"], id="no"), id="choices"
            )
            yield Input(
                placeholder="what should it do instead? (Enter to send, Esc to deny)",
                id="why",
            )

    def on_mount(self) -> None:
        self.query_one("#why").display = False
        choices = self.query_one("#choices", OptionList)
        choices.highlighted = 1
        self._point(1)
        choices.focus()
        self.set_waiting(self._waiting)

    def set_waiting(self, count: int) -> None:
        """Says how many more requests are queued behind this one."""
        self._waiting = count
        label = self.query_one("#waiting", Static)
        label.update(Text(f"{count} more waiting", style="dim") if count else "")
        label.display = bool(count)

    def _point(self, index: int) -> None:
        choices = self.query_one("#choices", OptionList)
        for position, name in enumerate(("yes", "no")):
            pointer = POINTER if position == index else "  "
            choices.replace_option_prompt(name, pointer + _LABELS[name])

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list.id == "choices":
            self._point(event.option_index)

    def on_key(self, event: events.Key) -> None:
        if self.query_one("#why").has_focus:
            return
        if event.key in ("up", "down"):
            self._armed = True
        elif event.key == "1" or event.character in ("y", "Y"):
            event.stop()
            self.dismiss((ApprovalAnswer.APPROVED, None))
        elif event.key == "2" or event.character in ("n", "N"):
            event.stop()
            self._ask_why()

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if isinstance(event.widget, OptionList):
            self._armed = True  # a press is deliberate; a pointer resting there is not

    def on_click(self, event: events.Click) -> None:
        box = self.query_one("#why", Input)
        (box if box.display else self.query_one("#choices", OptionList)).focus()

    def action_scroll_action(self, direction: int) -> None:
        scroll = self.query_one("#action-scroll", VerticalScroll)
        scroll.scroll_to(
            y=scroll.scroll_y + direction * max(1, scroll.size.height - 1), animate=False
        )

    def on_paste(self, event: events.Paste) -> None:
        event.stop()  # text from anywhere else is never an answer

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id == "yes" and self._armed:
            self.dismiss((ApprovalAnswer.APPROVED, None))
        else:
            self._ask_why()

    def _ask_why(self) -> None:
        box = self.query_one("#why", Input)
        box.display = True
        box.focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss((ApprovalAnswer.DENIED, event.value.strip()[:MAX_COMMENT_CHARS] or None))

    def action_deny(self) -> None:
        self.dismiss((ApprovalAnswer.DENIED, None))

    def action_cancel_task(self) -> None:
        self.dismiss((ApprovalAnswer.CANCELLED, None))


class TerminalApprover:
    """An `Approver` that asks in a dialog on the running app, one request at a time."""

    channel = UserChannel.CLI

    def __init__(self, app: App[None]) -> None:
        self._app = app
        self._lock = asyncio.Lock()
        self._pending = 0
        self._current: ApprovalScreen | None = None

    async def request(self, request: ApprovalRequest) -> ApprovalDecision:
        """Asks the user. With no app running there is nobody to ask, and the answer is no."""
        if not self._app.is_running:
            return ApprovalDecision(ApprovalAnswer.NO_APPROVER, request.user, self.channel)
        self._pending += 1
        self._announce()
        try:
            async with self._lock:
                answer, comment = await self._ask(request)
        finally:
            self._pending -= 1
            self._announce()
        return ApprovalDecision(answer, request.user, self.channel, comment)

    async def _ask(self, request: ApprovalRequest) -> Outcome:
        answered: asyncio.Future[Outcome] = asyncio.get_running_loop().create_future()
        screen = ApprovalScreen(request, self._pending - 1)
        self._current = screen

        def done(outcome: Outcome | None) -> None:
            if outcome is not None and not answered.done():
                answered.set_result(outcome)

        self._app.push_screen(screen, done)
        try:
            return await answered
        finally:
            self._current = None
            if self._app.is_running and self._app.screen is screen:
                self._app.pop_screen()  # the task was cancelled while the dialog was up

    def _announce(self) -> None:
        if self._current is not None:
            self._current.set_waiting(self._pending - 1)
