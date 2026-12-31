"""The words of the first-run onboarding: welcome, the key question, the plain steps, the end."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from io import StringIO
from typing import Protocol

from rich.console import Console
from rich.text import Text

from agentos.core.escape import escape_for_display
from agentos.core.models import PROVIDER_PAGES, ModelSpec, Provider

__all__ = [
    "Prompts",
    "colour_on",
    "done_line",
    "key_question_lines",
    "no_terminal_steps",
    "provider_name",
    "welcome_lines",
]


class Prompts(Protocol):
    """The onboarding questions asked some other way than line prompts (a screen).

    Escape or Ctrl-C raises `KeyboardInterrupt`: the wizard ends with nothing more saved.
    """

    def provider(self, heading: str, providers: Sequence[Provider], default: Provider) -> Provider:
        """Which provider; the default is highlighted."""
        ...

    def confirm(self, question: str) -> bool:
        """Yes or No; a third choice, skip, makes the next `secret` answer empty."""
        ...

    def secret(self, prompt: str) -> str:
        """The hidden key; empty means pick another provider."""
        ...


_NEXT = (
    "Next: `agentos` to chat, `agentos serve` for the server, `agentos --help` for every command."
)


def colour_on(environ: Mapping[str, str], interactive: bool) -> bool:
    """Colour only on a terminal that can show it, and never when `NO_COLOR` is set."""
    return (
        interactive and not environ.get("NO_COLOR") and environ.get("TERM", "") not in ("", "dumb")
    )


def _styled(text: str, style: str, colour: bool) -> str:
    if not colour:
        return text
    out = StringIO()
    Console(file=out, force_terminal=True, color_system="standard", width=10_000).print(
        Text(text, style=style), end=""
    )
    return out.getvalue()


def provider_name(provider: Provider) -> str:
    """The name the user knows the provider by."""
    page = PROVIDER_PAGES.get(provider)
    return page.display_name if page else provider.value


def welcome_lines(model: ModelSpec, *, colour: bool) -> list[str]:
    """The welcome and the three steps, shown before the first question."""
    return [
        _styled("Welcome to AgentOS. Three quick steps and you can start:", "bold", colour),
        f"  1. Pick a provider ({provider_name(model.provider)} is the default)",
        "  2. Paste its API key (hidden as you type)",
        "  3. Done",
    ]


def key_question_lines(
    provider: Provider, model: ModelSpec, secret_name: str, *, may_skip: bool, colour: bool
) -> list[str]:
    """What to say before asking for the key: what it is for, where it is kept, where to get it."""
    page = PROVIDER_PAGES.get(provider)
    lines = [
        _styled("Step 2 of 3: paste the key", "bold", colour),
        f"AgentOS needs your {escape_for_display(provider_name(provider))} API key "
        f"({escape_for_display(secret_name)}) to talk to {escape_for_display(str(model))}.",
    ]
    if page is not None:
        lines.append(f"Get one at {_styled(page.key_page, 'cyan underline', colour)}")
    lines.append(
        "It is kept in the Mac keychain (or in keys.env in the AgentOS home on a machine with "
        "no keychain) and is never shown or logged."
    )
    lines.append(
        "To use another provider, press Enter instead of a key."
        if may_skip
        else "To use another provider, run `agentos keys` again and pick it in step 1."
    )
    return lines


def done_line(model: ModelSpec, *, colour: bool) -> str:
    """The last line: the defaults that are set and what to type next."""
    return _styled(
        f"Step 3 of 3: done. Using {escape_for_display(str(model))}; files in the AgentOS folder "
        f"(other folders are asked for when needed), shell commands ask first. {_NEXT}",
        "green",
        colour,
    )


def no_terminal_steps(reason: str, provider: Provider, model: ModelSpec, secret_name: str) -> str:
    """The plain steps for a start with no key and nobody to ask."""
    name = escape_for_display(secret_name)
    page = PROVIDER_PAGES.get(provider)
    where = f" at {page.key_page}" if page else ""
    return "\n".join(
        [
            reason,
            f"AgentOS needs your {escape_for_display(provider_name(provider))} API key ({name}) "
            f"to talk to {escape_for_display(str(model))}.",
            f"  1. Get a key{where}",
            f"  2. In a terminal run `agentos keys` and paste it (hidden), or set it yourself: "
            f"export {name}=<your key>",
            "  3. Run `agentos` again",
            "To use another provider, run `agentos keys` and pick it, then "
            "`agentos config set model PROVIDER:MODEL`.",
        ]
    )
