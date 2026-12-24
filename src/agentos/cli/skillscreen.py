"""The skill review screen: the whole text of a skill, answered like the confirm screen."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any, ClassVar

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Static

from agentos.cli.confirm import ConfirmScreen
from agentos.cli.theme import ACCENT


class SkillReviewScreen(ConfirmScreen):
    """Shows a review (already escaped) in the question area, scrollable with Page Up and Down.

    The keys are the confirm screen's: the pointer starts on No, Enter alone is never yes, and
    pasted text is never an answer.
    """

    DEFAULT_CSS = """
    SkillReviewScreen #question { max-height: 70vh; overflow-y: auto; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("pageup", "scroll_review(-1)", priority=True),
        Binding("pagedown", "scroll_review(1)", priority=True),
    ]

    def __init__(self, title: str, review: str) -> None:
        super().__init__(title, "")
        self._review = review

    def on_mount(self) -> None:
        self.query_one("#question", Static).update(Text(self._review))

    def action_scroll_review(self, direction: int) -> None:
        question = self.query_one("#question", Static)
        if direction < 0:
            question.scroll_page_up(animate=False)
        else:
            question.scroll_page_down(animate=False)


class FetchingScreen(ModalScreen[bool]):
    """Shown while a download runs. Esc or Ctrl+C answers True, meaning stop it."""

    DEFAULT_CSS = f"""
    FetchingScreen {{ align: center bottom; background: ansi_default 0%; }}
    FetchingScreen #dialog {{ width: 100%; height: auto; border: round {ACCENT}; padding: 0 2;
                              margin: 0 1 1 1; background: ansi_default; }}
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "dismiss(True)", priority=True),
        Binding("ctrl+c", "dismiss(True)", priority=True),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static("Downloading the skill... (esc to cancel)")


async def run_cancellable[T](app: App[Any], job: Coroutine[Any, Any, T]) -> T | None:
    """Runs `job` as its own task behind a screen that Esc or Ctrl+C cancels; None if cancelled.

    An error the job raises is raised here.
    """
    task = asyncio.ensure_future(job)
    screen = FetchingScreen()

    def stopped(cancel: bool | None) -> None:
        if cancel:
            task.cancel()

    app.push_screen(screen, stopped)
    try:
        await asyncio.wait([task])
    finally:
        task.cancel()
        if app.screen is screen:
            await screen.dismiss(False)
    return None if task.cancelled() else task.result()
