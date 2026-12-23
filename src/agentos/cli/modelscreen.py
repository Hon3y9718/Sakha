"""The `/model` screen: pick a provider, then one of its models or type another name."""

from __future__ import annotations

from collections.abc import Callable
from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from agentos.cli.theme import ACCENT
from agentos.core.escape import escape_for_display
from agentos.core.models import SUGGESTED_MODELS, ModelSpec, ModelSpecError, Provider

_OTHER = "other"


class ModelScreen(ModalScreen[ModelSpec | None]):
    """Asks for a provider and a model; closes with the choice, or None if the user leaves."""

    DEFAULT_CSS = f"""
    ModelScreen {{ align: center bottom; background: ansi_default 0%; }}
    ModelScreen #dialog {{ width: 100%; height: auto; border: round {ACCENT}; padding: 0 2;
                           margin: 0 1 1 1; background: ansi_default; }}
    ModelScreen #title {{ color: {ACCENT}; text-style: bold; }}
    ModelScreen OptionList {{ height: auto; background: ansi_default; border: none; padding: 0; }}
    ModelScreen OptionList > .option-list--option-highlighted {{
        background: ansi_default; color: {ACCENT}; text-style: bold; }}
    ModelScreen #name {{ background: ansi_default; border: none; padding: 0; }}
    ModelScreen #problem {{ color: ansi_red; }}
    """
    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", priority=True)]

    def __init__(self, current: ModelSpec, has_key: Callable[[Provider], bool]) -> None:
        super().__init__()
        self._current = current
        self._has_key = has_key
        self._provider: Provider | None = None

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static("Choose a model", id="title")
            yield Static("Which provider? (Esc to cancel)", id="question")
            yield OptionList(*(self._provider_option(p) for p in Provider), id="providers")
            yield OptionList(id="models")
            yield Input(placeholder="the model name your provider gives it", id="name")
            yield Static("", id="problem")

    def _provider_option(self, provider: Provider) -> Option:
        note = ""
        if provider is self._current.provider:
            note = f"  (current: {escape_for_display(self._current.model)})"
        elif provider is not Provider.OLLAMA and not self._has_key(provider):
            note = "  (no key yet)"
        return Option(Text.assemble(provider.value, (note, "dim")), id=provider.value)

    def on_mount(self) -> None:
        self.query_one("#models").display = False
        self.query_one("#name").display = False
        providers = self.query_one("#providers", OptionList)
        providers.highlighted = list(Provider).index(self._current.provider)
        providers.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == "providers":
            self._show_models(Provider(event.option.id))
        elif event.option.id == _OTHER:
            self.query_one("#models").display = False
            box = self.query_one("#name", Input)
            box.display = True
            box.focus()
        elif self._provider is not None:
            self.dismiss(ModelSpec(self._provider, str(event.option.id)))

    def _show_models(self, provider: Provider) -> None:
        self._provider = provider
        self.query_one("#providers").display = False
        self.query_one("#question", Static).update(f"Which {provider.value} model?")
        models = self.query_one("#models", OptionList)
        for name in SUGGESTED_MODELS[provider]:
            models.add_option(Option(name, id=name))
        models.add_option(Option(Text("type another name", style="dim"), id=_OTHER))
        models.display = True
        models.highlighted = 0
        models.focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if self._provider is None:
            return
        try:
            spec = ModelSpec(self._provider, event.value.strip())
        except ModelSpecError:
            self.query_one("#problem", Static).update("That is not a usable model name.")
            return
        self.dismiss(spec)

    def action_cancel(self) -> None:
        self.dismiss(None)
