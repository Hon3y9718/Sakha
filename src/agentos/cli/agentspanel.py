"""The agents panel: one row per agent session, with a coloured dot and its state."""

from __future__ import annotations

from collections.abc import Sequence

from rich.text import Text
from textual.widgets import OptionList
from textual.widgets.option_list import Option

from agentos.cli.agents import AgentRow, AgentState
from agentos.cli.theme import ACCENT

DOT = "●"
_DOT_STYLES = {
    AgentState.IDLE: "dim",
    AgentState.RUNNING: ACCENT,
    AgentState.WAITING: "yellow",
    AgentState.DONE: "green",
    AgentState.FAILED: "red",
}


def row_text(row: AgentRow) -> Text:
    """`● name  state`, the dot coloured by the state."""
    return Text.assemble((DOT, _DOT_STYLES[row.state]), f" {row.name}  ", (row.state.value, "dim"))


class AgentsPanel(OptionList):
    """The list of agents; Up, Down and Enter are the list's own keys."""

    def show_rows(self, rows: Sequence[AgentRow]) -> None:
        """Redraws the rows, keeping the pointer where it was."""
        keep = self.highlighted or 0
        self.clear_options()
        self.add_options([Option(row_text(row)) for row in rows])
        self.highlighted = min(keep, len(rows) - 1)
