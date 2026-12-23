"""A yes or no question about a change to the user's settings."""

from __future__ import annotations

from typing import ClassVar

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from agentos.cli.approval import POINTER
from agentos.cli.theme import ACCENT
from agentos.core.escape import escape_for_display

_LABELS = {"yes": "1. Yes", "no": "2. No (esc)"}


class ConfirmScreen(ModalScreen[bool]):
    """Asks one question and takes the answer from the keyboard only. Enter alone is never yes.

    The pointer starts on No, and Enter takes Yes only after the user moved the pointer there
    themselves (or pressed the mouse on the list), as in the approval dialog.
    """

    DEFAULT_CSS = f"""
    ConfirmScreen {{ align: center bottom; background: ansi_default 0%; }}
    ConfirmScreen #dialog {{ width: 100%; height: auto; border: round {ACCENT}; padding: 0 2;
                             margin: 0 1 1 1; background: ansi_default; }}
    ConfirmScreen #title {{ color: {ACCENT}; text-style: bold; }}
    ConfirmScreen #question {{ margin-bottom: 1; }}
    ConfirmScreen #choices {{ height: auto; background: ansi_default; border: none; padding: 0; }}
    ConfirmScreen #choices > .option-list--option-highlighted {{
        background: ansi_default; color: {ACCENT}; text-style: bold; }}
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "answer(False)", priority=True),
        Binding("ctrl+c", "answer(False)", priority=True),
    ]

    def __init__(self, title: str, question: str) -> None:
        super().__init__()
        self._title = title
        self._question = question
        self._armed = False  # set only by the user's own Up, Down or mouse press

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static(Text(escape_for_display(self._title)), id="title")
            yield Static(Text(escape_for_display(self._question)), id="question")
            yield OptionList(
                Option(_LABELS["yes"], id="yes"), Option(_LABELS["no"], id="no"), id="choices"
            )

    def on_mount(self) -> None:
        choices = self.query_one("#choices", OptionList)
        choices.highlighted = 1
        self._point(1)
        choices.focus()

    def _point(self, index: int) -> None:
        choices = self.query_one("#choices", OptionList)
        for position, name in enumerate(("yes", "no")):
            pointer = POINTER if position == index else "  "
            choices.replace_option_prompt(name, pointer + _LABELS[name])

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        self._point(event.option_index)

    def on_key(self, event: events.Key) -> None:
        if event.key in ("up", "down"):
            self._armed = True
        elif event.key == "1" or event.character in ("y", "Y"):
            event.stop()
            self.dismiss(True)
        elif event.key == "2" or event.character in ("n", "N"):
            event.stop()
            self.dismiss(False)

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if isinstance(event.widget, OptionList):
            self._armed = True  # a press is deliberate; a pointer resting there is not

    def on_paste(self, event: events.Paste) -> None:
        event.stop()  # text from anywhere else is never an answer

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id == "yes" and self._armed)

    def action_answer(self, answer: bool) -> None:
        self.dismiss(answer)
