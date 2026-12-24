"""The `/keys` screen: pick a provider, type its key with the letters hidden."""

from __future__ import annotations

from collections.abc import Mapping
from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from agentos.cli.keys import TRIES
from agentos.cli.secrets import LayeredSecretStore
from agentos.cli.theme import ACCENT
from agentos.core.config import default_secret_name
from agentos.core.escape import escape_for_display
from agentos.core.models import Provider
from agentos.core.secrets import Secret, SecretError

_PROVIDERS = [provider for provider in Provider if provider is not Provider.OLLAMA]


class KeyScreen(ModalScreen[str | None]):
    """Asks for a provider and a key and saves it; closes with a line to show, or None."""

    DEFAULT_CSS = f"""
    KeyScreen {{ align: center bottom; background: ansi_default 0%; }}
    KeyScreen #dialog {{ width: 100%; height: auto; border: round {ACCENT}; padding: 0 2;
                         margin: 0 1 1 1; background: ansi_default; }}
    KeyScreen #title {{ color: {ACCENT}; text-style: bold; }}
    KeyScreen #providers {{ height: auto; background: ansi_default; border: none; padding: 0; }}
    KeyScreen #providers > .option-list--option-highlighted {{
        background: ansi_default; color: {ACCENT}; text-style: bold; }}
    KeyScreen #secret {{ background: ansi_default; border: none; padding: 0; }}
    KeyScreen #problem {{ color: ansi_red; }}
    """
    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", priority=True)]

    def __init__(
        self,
        store: LayeredSecretStore,
        names: Mapping[Provider, str],
        provider: Provider | None = None,
    ) -> None:
        super().__init__()
        self._store = store
        self._names = names
        self._provider = provider
        self._chosen = provider is not None  # the key is for a model being switched to
        self._failures = 0

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static("Add an API key", id="title")
            yield Static("Which provider is the key for? (Esc to cancel)", id="question")
            yield OptionList(*(Option(p.value, id=p.value) for p in _PROVIDERS), id="providers")
            yield Input(password=True, placeholder="paste the key (hidden)", id="secret")
            yield Static("", id="problem")

    def on_mount(self) -> None:
        self.query_one("#secret").display = False
        if self._provider is not None:
            self._ask_for_key(self._provider)
            return
        providers = self.query_one("#providers", OptionList)
        providers.highlighted = 0
        providers.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self._provider = Provider(event.option.id)
        self._ask_for_key(self._provider)

    def _ask_for_key(self, provider: Provider) -> None:
        self.query_one("#providers").display = False
        self.query_one("#question", Static).update(f"Key for {provider.value}:")
        box = self.query_one("#secret", Input)
        box.display = True
        box.focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        provider = self._provider
        if provider is None:
            return
        try:
            secret = Secret(event.value.strip())
        except SecretError as error:
            self._failures += 1
            if self._failures >= TRIES:
                self.dismiss("Nothing was saved.")
                return
            event.input.value = ""
            problem = f"That key can't be used: {escape_for_display(str(error))}. Try again."
            self.query_one("#problem", Static).update(Text(problem))
            return
        self.dismiss(self._save(self._names.get(provider) or default_secret_name(provider), secret))

    def _save(self, name: str, secret: Secret) -> str:
        try:
            saved = self._store.save(name, secret)
        except SecretError as error:
            return f"The key could not be saved: {escape_for_display(str(error))}"
        if not saved:
            return (
                "This machine has no keychain, so the key cannot be kept here. "
                f"Set {name} in the environment instead."
            )
        line = f"Saved {name} in the keychain."
        if not self._chosen:
            line += " It is used from the next start."
        try:
            _, source = self._store.lookup(name)
        except SecretError:
            return line
        return line if source == "keychain" else f"{line} The {source} is used first."

    def action_cancel(self) -> None:
        self.dismiss(None)
