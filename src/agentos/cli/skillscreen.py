"""The skill review screen: the whole text of a skill, answered like the confirm screen."""

from __future__ import annotations

from typing import ClassVar

from rich.text import Text
from textual.binding import Binding, BindingType
from textual.widgets import Static

from agentos.cli.confirm import ConfirmScreen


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
