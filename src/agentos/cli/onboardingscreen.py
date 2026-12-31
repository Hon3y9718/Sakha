"""The onboarding questions on a screen: a provider list, a yes/no/skip choice, a hidden key."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import ClassVar

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from agentos.cli.theme import ACCENT
from agentos.core.escape import escape_for_display
from agentos.core.models import Provider

_STYLE = f"""
#dialog {{ width: 100%; height: auto; border: round {ACCENT}; padding: 0 2; }}
#title {{ color: {ACCENT}; text-style: bold; }}
OptionList {{ height: auto; background: ansi_default; border: none; padding: 0; }}
OptionList > .option-list--option-highlighted {{
    background: ansi_default; color: {ACCENT}; text-style: bold; }}
Input {{ background: ansi_default; border: none; padding: 0; }}
"""
_CANCEL: list[BindingType] = [
    Binding("escape", "cancel", priority=True),
    Binding("ctrl+c", "cancel", priority=True),
]


def use_screen(environ: Mapping[str, str], stdin_tty: bool, stdout_tty: bool) -> bool:
    """True when the questions can go on a screen; otherwise the plain prompts run."""
    return (
        stdin_tty
        and stdout_tty
        and environ.get("TERM", "") not in ("", "dumb")
        and not environ.get("NO_COLOR")
        and not environ.get("CI")
    )


class _Question(App[str | None]):
    """One question; closes with the answer, or None on Escape or Ctrl-C."""

    CSS = _STYLE
    BINDINGS: ClassVar[list[BindingType]] = _CANCEL

    def __init__(self, title: str) -> None:
        super().__init__()
        self._title = title

    def action_cancel(self) -> None:
        self.exit(None)

    def _title_bar(self) -> Static:
        return Static(Text(escape_for_display(self._title)), id="title")


class ProviderApp(_Question):
    """The provider list: arrow keys and Enter, or a click; the default is highlighted."""

    def __init__(self, heading: str, providers: Sequence[Provider], default: Provider) -> None:
        super().__init__(heading)
        self._providers = providers
        self._default = default

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield self._title_bar()
            yield OptionList(
                *(Option(Text(escape_for_display(p.value)), id=p.value) for p in self._providers),
                id="providers",
            )

    def on_mount(self) -> None:
        choices = self.query_one(OptionList)
        choices.highlighted = list(self._providers).index(self._default)
        choices.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.exit(event.option.id)


_CHOICES = {"yes": "1. Yes", "no": "2. No (esc)", "skip": "3. Skip this provider"}
_CHOICE_KEYS = {"1": "yes", "y": "yes", "2": "no", "n": "no", "3": "skip", "s": "skip"}


class ConfirmApp(_Question):
    """Yes, No or Skip this provider; the highlight starts on No so Enter alone never says yes."""

    def __init__(self, question: str) -> None:
        super().__init__(question)

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield self._title_bar()
            yield OptionList(*(Option(label, id=name) for name, label in _CHOICES.items()))

    def on_mount(self) -> None:
        choices = self.query_one(OptionList)
        choices.highlighted = 1
        choices.focus()

    def on_key(self, event: events.Key) -> None:
        choice = _CHOICE_KEYS.get(event.character or "")
        if choice is not None:
            event.stop()
            self.exit(choice)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.exit(event.option.id)

    def on_paste(self, event: events.Paste) -> None:
        event.stop()  # pasted text is never an answer


class KeyApp(_Question):
    """The hidden key field; Enter with nothing typed answers with an empty string."""

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield self._title_bar()
            yield Input(password=True, placeholder="paste the key (hidden)")

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        answer = event.value
        event.input.value = ""  # the screen keeps no copy of the key
        self.exit(answer)


def run_inline(app: App[str | None]) -> str | None:
    """Shows one question under the shell prompt and removes it when answered."""
    return app.run(inline=True)


class ScreenPrompts:
    """The onboarding questions as screens, in the same order as the plain ones."""

    def __init__(self, run: Callable[[App[str | None]], str | None] = run_inline) -> None:
        self._run = run
        self._skipped = False

    def _ask(self, app: App[str | None]) -> str:
        answer = self._run(app)
        if answer is None:
            raise KeyboardInterrupt
        return answer

    def provider(self, heading: str, providers: Sequence[Provider], default: Provider) -> Provider:
        return Provider(self._ask(ProviderApp(heading, providers, default)))

    def confirm(self, question: str) -> bool:
        answer = self._ask(ConfirmApp(question))
        self._skipped = answer == "skip"
        return answer != "no"

    def secret(self, prompt: str) -> str:
        if self._skipped:  # Skip answers the key question as an empty Enter does
            self._skipped = False
            return ""
        return self._ask(KeyApp(prompt.rstrip(": ")))
