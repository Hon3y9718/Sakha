"""The full transcript: every tool call's input and output, as the audit log holds them."""

from __future__ import annotations

from collections.abc import Sequence
from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from agentos.cli.theme import ACCENT

EMPTY = "Nothing has been recorded yet. Esc closes this."


class TranscriptScreen(ModalScreen[None]):
    """Shows already escaped lines, scrollable; Esc closes."""

    DEFAULT_CSS = f"""
    TranscriptScreen {{ background: ansi_default; }}
    TranscriptScreen #title {{ color: {ACCENT}; text-style: bold; padding: 0 1; }}
    TranscriptScreen #body {{ height: 1fr; padding: 0 1; background: ansi_default; }}
    """
    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "dismiss", priority=True)]

    def __init__(self, lines: Sequence[str]) -> None:
        super().__init__()
        self._lines = lines

    def compose(self) -> ComposeResult:
        yield Static("Transcript (Esc closes, arrows scroll)", id="title")
        with VerticalScroll(id="body"):
            yield Static(Text("\n".join(self._lines) if self._lines else EMPTY))

    def on_mount(self) -> None:
        self.query_one("#body").focus()
