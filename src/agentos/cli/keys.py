"""The first-run key prompt: asks which provider, takes the key and saves it. No model is called."""

from __future__ import annotations

import getpass
import os
import sys
from collections.abc import Callable, Mapping, Sequence

import keyring

from agentos.cli.onboarding import key_question_lines
from agentos.cli.secrets import LayeredSecretStore
from agentos.core.config import default_secret_name
from agentos.core.models import SUGGESTED_MODELS, ModelSpec, Provider
from agentos.core.secrets import Secret, SecretError, SecretNotFoundError

TRIES = 3
_ASKS_FOR_KEY = [provider for provider in Provider if provider is not Provider.OLLAMA]


def choose_provider(
    ask: Callable[[str], str],
    say: Callable[[str], None],
    providers: Sequence[Provider],
    heading: str = "Which provider is the key for?",
    prompt: str = "Which provider is this key for? (number or name): ",
    default: Provider | None = None,
) -> Provider | None:
    """Asks for one of the providers by number or name; None on `q` or three wrong answers.

    With a `default`, an empty answer picks it.
    """
    say(heading)
    for number, provider in enumerate(providers, start=1):
        say(f"  {number}. {provider.value}")
    for _ in range(TRIES):
        answer = ask(prompt).strip().lower()
        if answer in ("q", "quit"):
            return None
        if not answer and default is not None:
            return default
        for number, provider in enumerate(providers, start=1):
            if answer in (str(number), provider.value):
                return provider
        say("That is not one of the providers listed.")
    return None


def _ask_for_key(
    ask_secret: Callable[[str], str], say: Callable[[str], None], may_skip: bool
) -> Secret | None:
    prompt = "Paste the key (what you type is hidden)"
    if may_skip:
        prompt += ", or press Enter to use another provider"
    for _ in range(TRIES):
        text = ask_secret(f"{prompt}: ").strip()
        if may_skip and not text:
            return None
        try:
            return Secret(text)
        except SecretError as error:
            say(f"That key can't be used: {error}.")
    return None


def add_key(
    store: LayeredSecretStore,
    names: Mapping[Provider, str],
    *,
    ask: Callable[[str], str],
    ask_secret: Callable[[str], str],
    say: Callable[[str], None],
    interactive: bool,
    provider: Provider | None = None,
    model: ModelSpec | None = None,
    may_skip: bool = False,
    colour: bool = False,
) -> str | None:
    """Asks for a provider (unless given) and its key and saves it; returns its name, or None.

    With `may_skip`, pressing Enter instead of a key gives up on this provider. `model` is what
    the key is for (the provider's suggested model if not given).
    """
    if not interactive:
        say(
            "There is no terminal to ask on. Run `uv run python -m agentos.cli.keys` in a "
            "terminal, or set the key yourself, for example: export ANTHROPIC_API_KEY=<your key>"
        )
        return None
    provider = provider or choose_provider(ask, say, _ASKS_FOR_KEY)
    if provider is None:
        say("Nothing was saved.")
        return None
    name = names.get(provider) or default_secret_name(provider)
    try:
        _, source = store.lookup(name)
    except SecretNotFoundError:
        pass
    except SecretError as error:
        say(f"The value already set for {name} is not usable: {error}")
    else:
        say(f"A key for {name} is already set in the {source}.")
        if ask("Add another key to the keychain anyway? [y/N]: ").strip().lower() not in (
            "y",
            "yes",
        ):
            say("Nothing was changed.")
            return None
        if source != "keychain":
            say(f"The {source} is used first, so the new key is used only if that is removed.")
    model = model or ModelSpec(provider, SUGGESTED_MODELS[provider][0])
    for line in key_question_lines(provider, model, name, may_skip=may_skip, colour=colour):
        say(line)
    secret = _ask_for_key(ask_secret, say, may_skip)
    if secret is None:
        say("Nothing was saved.")
        return None
    try:
        saved = store.save(name, secret)
    except SecretError as error:
        say(f"The key could not be saved: {error}")
        return None
    if saved:
        say(f"Saved {name} in the keychain.")
    else:
        store.remember(name, secret)
        say(
            "This machine has no keychain, so the key is used for this run only and is not "
            f"saved anywhere. To keep it, set it yourself: export {name}=<your key>"
        )
    return name


def main() -> int:
    """`uv run python -m agentos.cli.keys`: 0 if a key was added, 1 if not."""
    store = LayeredSecretStore(
        environ=os.environ,
        dotenv=None,
        keychain=keyring,
        warn=lambda message: print(message, file=sys.stderr),
    )
    added = add_key(
        store,
        {},
        ask=input,
        ask_secret=getpass.getpass,
        say=print,
        interactive=sys.stdin.isatty(),
    )
    return 0 if added else 1


if __name__ == "__main__":
    raise SystemExit(main())
