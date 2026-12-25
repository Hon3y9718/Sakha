"""The folder question: a few choices answered from the keyboard only."""

from __future__ import annotations

from collections.abc import Sequence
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

NO = "no"
CANCEL = "cancel"


class GrantScreen(ModalScreen[str]):
    """Asks one question with numbered choices; gives the id of the one chosen.

    The last choice must be `NO`. The pointer starts on it, Enter takes another choice only after
    the user moved the pointer themselves, and Esc is No. Ctrl+C gives `CANCEL`.
    """

    DEFAULT_CSS = f"""
    GrantScreen {{ align: center bottom; background: ansi_default 0%; }}
    GrantScreen #dialog {{ width: 100%; height: auto; border: round {ACCENT}; padding: 0 2;
                           margin: 0 1 1 1; background: ansi_default; }}
    GrantScreen #title {{ color: {ACCENT}; text-style: bold; }}
    GrantScreen #question {{ margin-bottom: 1; }}
    GrantScreen #choices {{ height: auto; background: ansi_default; border: none; padding: 0; }}
    GrantScreen #choices > .option-list--option-highlighted {{
        background: ansi_default; color: {ACCENT}; text-style: bold; }}
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", f"answer('{NO}')", priority=True),
        Binding("ctrl+c", f"answer('{CANCEL}')", priority=True),
    ]

    def __init__(self, title: str, question: str, choices: Sequence[tuple[str, str]]) -> None:
        super().__init__()
        self._title = title
        self._question = question
        self._choices = tuple(
            (name, f"{number}. {label}") for number, (name, label) in enumerate(choices, 1)
        )
        self._armed = False  # set only by the user's own Up, Down or mouse press

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static(Text(escape_for_display(self._title)), id="title")
            yield Static(Text(escape_for_display(self._question, keep_layout=True)), id="question")
            yield OptionList(
                *(Option(label, id=name) for name, label in self._choices), id="choices"
            )

    def on_mount(self) -> None:
        choices = self.query_one("#choices", OptionList)
        choices.highlighted = len(self._choices) - 1
        self._point(len(self._choices) - 1)
        choices.focus()

    def _point(self, index: int) -> None:
        choices = self.query_one("#choices", OptionList)
        for position, (name, label) in enumerate(self._choices):
            choices.replace_option_prompt(name, (POINTER if position == index else "  ") + label)

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        self._point(event.option_index)

    def on_key(self, event: events.Key) -> None:
        if event.key in ("up", "down"):
            self._armed = True
        elif event.character is not None and event.character.isdecimal():
            event.stop()
            number = int(event.character)
            if 1 <= number <= len(self._choices):
                self.dismiss(self._choices[number - 1][0])

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if isinstance(event.widget, OptionList):
            self._armed = True  # a press is deliberate; a pointer resting there is not

    def on_paste(self, event: events.Paste) -> None:
        event.stop()  # text from anywhere else is never an answer

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id if self._armed and event.option.id else NO)

    def action_answer(self, answer: str) -> None:
        self.dismiss(answer)
