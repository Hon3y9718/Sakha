"""Acceptance tests for the first-run key prompt (docs/PLAN.md, SEC 19-24)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from agentos.cli.keys import add_key
from agentos.cli.secrets import SERVICE, LayeredSecretStore
from agentos.core.config import default_secret_name
from agentos.core.models import Provider
from agentos.core.secrets import SecretNotFoundError
from tests.support.keychain import FakeKeychain

KEY = "sk-new-key-0123456789abcdef"
OLD_KEY = "sk-old-key-0123456789abcdef"
ASKS_FOR_KEY = [p for p in Provider if p is not Provider.OLLAMA]


class Console:
    """Scripted answers; remembers everything that was asked and said."""

    def __init__(self, answers: list[str] | None = None, secrets: list[str] | None = None) -> None:
        self._answers = list(answers or [])
        self._secrets = list(secrets or [])
        self.asked: list[str] = []
        self.asked_secret: list[str] = []
        self.said: list[str] = []

    def ask(self, prompt: str) -> str:
        self.asked.append(prompt)
        return self._answers.pop(0)

    def ask_secret(self, prompt: str) -> str:
        self.asked_secret.append(prompt)
        return self._secrets.pop(0)

    def say(self, text: str) -> None:
        self.said.append(text)

    def everything_shown(self) -> str:
        return "\n".join([*self.asked, *self.asked_secret, *self.said])


def run(
    console: Console,
    keychain: FakeKeychain | None = None,
    *,
    environ: dict[str, str] | None = None,
    names: dict[Provider, str] | None = None,
    interactive: bool = True,
) -> tuple[str | None, LayeredSecretStore, FakeKeychain]:
    keychain = keychain or FakeKeychain()
    store = LayeredSecretStore(
        environ=environ or {}, dotenv=None, keychain=keychain, warn=console.say
    )
    saved = add_key(
        store,
        names or {},
        ask=console.ask,
        ask_secret=console.ask_secret,
        say=console.say,
        interactive=interactive,
    )
    return saved, store, keychain


# SEC 19: which provider


def test_sec_19_every_provider_that_needs_a_key_is_listed_and_ollama_is_not() -> None:
    console = Console(["1"], [KEY])
    run(console)
    shown = "\n".join(console.said)
    for number, provider in enumerate(ASKS_FOR_KEY, start=1):
        assert f"  {number}. {provider.value}" in console.said
    assert "ollama" not in shown


@pytest.mark.parametrize(
    ("answer", "provider"),
    [
        ("1", ASKS_FOR_KEY[0]),
        (str(len(ASKS_FOR_KEY)), ASKS_FOR_KEY[-1]),
        ("gemini", Provider.GEMINI),
        (" OpenAI ", Provider.OPENAI),
    ],
)
def test_sec_19_a_provider_is_chosen_by_number_or_by_name_in_any_case(
    answer: str, provider: Provider
) -> None:
    saved, _, keychain = run(Console([answer], [KEY]))
    assert saved == default_secret_name(provider)
    assert keychain.items == {(SERVICE, saved): KEY}


def test_sec_19_a_wrong_answer_is_asked_again_but_only_three_times() -> None:
    console = Console(["0", "ollama", f"{len(ASKS_FOR_KEY) + 1}", "gemini"], [KEY])
    saved, _, _ = run(console)
    assert saved is None
    assert console.asked_secret == []
    assert len(console.asked) == 3
    saved, _, _ = run(Console(["nope", "", "gemini"], [KEY]))
    assert saved == "GEMINI_API_KEY"


# SEC 20: the key itself


def test_sec_20_the_key_is_asked_for_only_through_the_hidden_input() -> None:
    console = Console(["anthropic"], [f"  {KEY}\n"])
    saved, store, _ = run(console)
    assert console.asked_secret
    assert console.asked == ["Which provider is this key for? (number or name): "]
    assert store.get(saved or "").reveal() == KEY
    assert KEY not in console.everything_shown()


def test_sec_20_a_key_that_cannot_be_used_is_explained_without_it_and_asked_for_again() -> None:
    console = Console(["anthropic"], ["short", "bell\x07-key-0123456789", KEY])
    saved, _, keychain = run(console)
    assert saved == "ANTHROPIC_API_KEY"
    assert keychain.items == {(SERVICE, "ANTHROPIC_API_KEY"): KEY}
    shown = console.everything_shown()
    assert "can't be used" in shown
    assert "short" not in shown.replace("shortcut", "")
    assert len(console.asked_secret) == 3


def test_sec_20_after_three_unusable_keys_it_gives_up_and_saves_nothing() -> None:
    console = Console(["anthropic"], ["short", "short", "short", KEY])
    saved, _, keychain = run(console)
    assert saved is None
    assert keychain.items == {}
    assert len(console.asked_secret) == 3
    assert "nothing" in console.everything_shown().lower()


# SEC 21: saving


def test_sec_21_a_key_is_saved_under_the_configured_name_read_back_and_the_user_told() -> None:
    console = Console(["gemini"], [KEY])
    saved, store, keychain = run(console, names={Provider.GEMINI: "MY_GEMINI_KEY"})
    assert saved == "MY_GEMINI_KEY"
    assert keychain.items == {(SERVICE, "MY_GEMINI_KEY"): KEY}
    assert ("get", SERVICE, "MY_GEMINI_KEY") in keychain.calls
    assert any("MY_GEMINI_KEY" in line and "keychain" in line for line in console.said)
    assert store.lookup("MY_GEMINI_KEY")[1] == "keychain"


@pytest.mark.parametrize(
    ("answer", "replaced"), [("", False), ("n", False), ("y", True), ("YES", True)]
)
def test_sec_21_a_key_that_is_already_saved_is_only_replaced_if_the_user_says_yes(
    answer: str, replaced: bool
) -> None:
    keychain = FakeKeychain({(SERVICE, "ANTHROPIC_API_KEY"): OLD_KEY})
    console = Console(["anthropic", answer], [KEY])
    saved, _, _ = run(console, keychain)
    assert keychain.items == {(SERVICE, "ANTHROPIC_API_KEY"): KEY if replaced else OLD_KEY}
    assert (saved is not None) is replaced
    assert any("already" in line and "keychain" in line for line in console.said)


def test_sec_21_a_key_found_earlier_in_the_order_is_named_and_the_user_is_warned_it_wins() -> None:
    console = Console(["anthropic", "y"], [KEY])
    saved, store, keychain = run(console, environ={"ANTHROPIC_API_KEY": OLD_KEY})
    assert saved == "ANTHROPIC_API_KEY"
    assert keychain.items == {(SERVICE, "ANTHROPIC_API_KEY"): KEY}
    shown = "\n".join(console.said)
    assert "environment" in shown
    assert "used first" in shown
    assert store.lookup("ANTHROPIC_API_KEY")[1] == "environment"
    assert OLD_KEY not in console.everything_shown()


def test_sec_21_an_existing_value_that_is_not_a_valid_key_is_reported_and_the_prompt_goes_on() -> (
    None
):
    console = Console(["anthropic", "y"], [KEY])
    saved, _, keychain = run(console, environ={"ANTHROPIC_API_KEY": "short"})
    assert saved == "ANTHROPIC_API_KEY"
    assert keychain.items == {(SERVICE, "ANTHROPIC_API_KEY"): KEY}
    assert any("environment" in line and "ANTHROPIC_API_KEY" in line for line in console.said)


def test_sec_21_a_keychain_that_fails_is_reported_and_nothing_is_claimed_saved() -> None:
    from keyring.errors import KeyringLocked

    console = Console(["anthropic"], [KEY])
    saved, _, _ = run(console, FakeKeychain(error=KeyringLocked("locked")))
    assert saved is None
    assert "could not be" in "\n".join(console.said)
    assert KEY not in console.everything_shown()


# SEC 22: no keychain


def test_sec_22_with_no_keychain_the_key_is_used_for_this_run_only_and_no_file_is_written(
    tmp_path: Path,
) -> None:
    before = sorted(os.listdir("."))
    console = Console(["anthropic"], [KEY])
    saved, store, _ = run(console, FakeKeychain(absent=True))
    assert saved == "ANTHROPIC_API_KEY"
    assert store.lookup("ANTHROPIC_API_KEY")[0].reveal() == KEY
    assert store.lookup("ANTHROPIC_API_KEY")[1] == "this run"
    shown = "\n".join(console.said)
    assert "this run only" in shown
    assert "export ANTHROPIC_API_KEY=<your key>" in shown
    assert KEY not in console.everything_shown()
    assert sorted(os.listdir(".")) == before
    assert os.listdir(tmp_path) == []


# SEC 23 and 24


@pytest.mark.parametrize("scenario", ["saved", "no_keychain", "refused", "bad_key"])
def test_sec_23_the_key_is_never_shown_asked_for_in_a_prompt_or_put_in_an_argument(
    scenario: str,
) -> None:
    console = Console(
        ["anthropic"], ["short", "short", "short"] if scenario == "bad_key" else [KEY]
    )
    keychain = FakeKeychain(absent=scenario == "no_keychain", corrupts=scenario == "refused")
    run(console, keychain)
    assert KEY not in console.everything_shown()
    assert all(KEY not in prompt for prompt in [*console.asked, *console.asked_secret])


def test_sec_24_without_a_terminal_it_does_not_ask_anything_and_saves_nothing() -> None:
    console = Console()
    saved, _, keychain = run(console, interactive=False)
    assert saved is None
    assert console.asked == []
    assert console.asked_secret == []
    assert keychain.calls == []
    shown = "\n".join(console.said)
    assert "terminal" in shown
    assert "export" in shown


def test_sec_24_the_command_run_without_a_terminal_says_how_and_exits_with_one() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "agentos.cli.keys"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 1
    assert "terminal" in result.stdout + result.stderr


def test_sec_20_the_prompt_loads_no_model_or_network_code() -> None:
    probe = (
        "import sys\n"
        "from agentos.cli.keys import add_key\n"
        "from agentos.cli.secrets import LayeredSecretStore\n"
        "store = LayeredSecretStore(environ={}, dotenv=None, keychain=None, warn=print)\n"  # type: ignore
        "add_key(store, {}, ask=input, ask_secret=input, say=print, interactive=False)\n"
        "print([m for m in sys.modules if m.startswith('agentos.models') or m == 'httpx'])"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, timeout=60, check=True
    )
    assert result.stdout.strip().splitlines()[-1] == "[]"


def test_sec_16_the_names_the_prompt_saves_are_found_by_the_store_afterwards() -> None:
    saved, store, _ = run(Console(["groq"], [KEY]))
    assert store.get(saved or "").reveal() == KEY
    with pytest.raises(SecretNotFoundError):
        store.get("SOMETHING_ELSE_KEY")


# STA 5: a provider that is already known is not asked for again


def test_sta_5_a_given_provider_skips_the_provider_question_and_saves_under_its_name() -> None:
    console = Console(secrets=[KEY])
    keychain = FakeKeychain()
    store = LayeredSecretStore(environ={}, dotenv=None, keychain=keychain, warn=console.say)
    saved = add_key(
        store,
        {Provider.GEMINI: "MY_GEMINI"},
        ask=console.ask,
        ask_secret=console.ask_secret,
        say=console.say,
        interactive=True,
        provider=Provider.GEMINI,
    )
    assert saved == "MY_GEMINI"
    assert console.asked == []
    assert keychain.items == {(SERVICE, "MY_GEMINI"): KEY}


# MODEL 3: pressing Enter instead of a key gives up on this provider


def give(console: Console, *, may_skip: bool) -> str | None:
    store = LayeredSecretStore(environ={}, dotenv=None, keychain=FakeKeychain(), warn=console.say)
    return add_key(
        store,
        {},
        ask=console.ask,
        ask_secret=console.ask_secret,
        say=console.say,
        interactive=True,
        provider=Provider.OPENAI,
        may_skip=may_skip,
    )


def test_model_3_with_skipping_allowed_enter_gives_up_at_once_and_the_prompt_says_so() -> None:
    console = Console(secrets=["", KEY])
    assert give(console, may_skip=True) is None
    assert len(console.asked_secret) == 1
    assert "another provider" in console.asked_secret[0]


def test_model_3_without_skipping_an_empty_answer_is_an_unusable_key_asked_for_again() -> None:
    console = Console(secrets=["", KEY])
    assert give(console, may_skip=False) == "OPENAI_API_KEY"
    assert len(console.asked_secret) == 2
    assert "another provider" not in console.asked_secret[0]


@pytest.mark.parametrize("word", ["q", "quit", "QUIT"])
def test_model_3_q_or_quit_leaves_the_provider_list_at_once(word: str) -> None:
    console = Console([word, "gemini"], [KEY])
    saved, _, _ = run(console)
    assert saved is None
    assert len(console.asked) == 1
