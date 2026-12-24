"""Acceptance tests for the secret store (docs/PLAN.md, SEC 1-2 and 9-17)."""

import os
import signal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from keyring.errors import KeyringLocked

from agentos.cli.secrets import (
    SERVICE,
    LayeredSecretStore,
    dotenv_path_for,
    read_dotenv_value,
)
from agentos.core.secrets import Secret, SecretError, SecretNotFoundError
from tests.support.keychain import FakeKeychain

NAME = "ANTHROPIC_API_KEY"
KEY = "sk-ant-key-0123456789abcdef"
ENV_KEY = "sk-env-key-0123456789abcdef"
DOTENV_KEY = "sk-dotenv-key-0123456789abcdef"
CHAIN_KEY = "sk-chain-key-0123456789abcdef"
TYPED_KEY = "sk-typed-key-0123456789abcdef"


class World:
    """A store over temporary files, with every warning it gives collected."""

    def __init__(
        self,
        folder: Path,
        *,
        environ: dict[str, str] | None = None,
        dotenv_text: str | None = None,
        dotenv_mode: int = 0o600,
        use_dotenv: bool = True,
        keychain: FakeKeychain | None = None,
    ) -> None:
        self.dotenv = folder / ".env"
        if dotenv_text is not None:
            self.dotenv.write_text(dotenv_text)
            self.dotenv.chmod(dotenv_mode)
        self.warnings: list[str] = []
        self.keychain = keychain or FakeKeychain()
        self.store = LayeredSecretStore(
            environ=environ or {},
            dotenv=self.dotenv if use_dotenv else None,
            keychain=self.keychain,
            warn=self.warnings.append,
        )


def keychain_with(value: str, name: str = NAME) -> FakeKeychain:
    return FakeKeychain({(SERVICE, name): value})


# SEC 1 and 9: where a key comes from, in order


@pytest.mark.parametrize(
    ("env", "dotenv", "keychain", "expected"),
    [
        (ENV_KEY, DOTENV_KEY, CHAIN_KEY, (ENV_KEY, "environment")),
        (None, DOTENV_KEY, CHAIN_KEY, (DOTENV_KEY, ".env")),
        ("", DOTENV_KEY, CHAIN_KEY, (DOTENV_KEY, ".env")),
        (None, None, CHAIN_KEY, (CHAIN_KEY, "keychain")),
        ("", None, CHAIN_KEY, (CHAIN_KEY, "keychain")),
        (None, "", CHAIN_KEY, (CHAIN_KEY, "keychain")),
        (ENV_KEY, None, None, (ENV_KEY, "environment")),
        (None, DOTENV_KEY, None, (DOTENV_KEY, ".env")),
        (None, None, KEY, (KEY, "keychain")),
    ],
)
def test_sec_9_the_first_source_that_has_the_key_wins_and_empty_passes_the_question_on(
    env: str | None,
    dotenv: str | None,
    keychain: str | None,
    expected: tuple[str, str],
    tmp_path: Path,
) -> None:
    world = World(
        tmp_path,
        environ={} if env is None else {NAME: env},
        dotenv_text=None if dotenv is None else f"{NAME}={dotenv}\n",
        keychain=keychain_with(keychain) if keychain else None,
    )
    secret, source = world.store.lookup(NAME)
    assert (secret.reveal(), source) == expected
    assert world.store.get(NAME).reveal() == expected[0]


def test_sec_9_a_key_typed_for_this_run_is_used_ahead_of_every_other_source(tmp_path: Path) -> None:
    world = World(
        tmp_path,
        environ={NAME: ENV_KEY},
        dotenv_text=f"{NAME}={DOTENV_KEY}\n",
        keychain=keychain_with(CHAIN_KEY),
    )
    world.store.remember(NAME, Secret(TYPED_KEY))
    secret, source = world.store.lookup(NAME)
    assert (secret.reveal(), source) == (TYPED_KEY, "this run")


def test_sec_9_other_secrets_are_not_mixed_up(tmp_path: Path) -> None:
    world = World(tmp_path, environ={"OPENAI_API_KEY": ENV_KEY}, keychain=keychain_with(CHAIN_KEY))
    assert world.store.get("OPENAI_API_KEY").reveal() == ENV_KEY
    assert world.store.get(NAME).reveal() == CHAIN_KEY


def test_sec_9_the_keychain_is_asked_under_the_agentos_service_and_only_if_needed(
    tmp_path: Path,
) -> None:
    world = World(tmp_path, environ={NAME: ENV_KEY})
    world.store.get(NAME)
    assert world.keychain.calls == []
    world = World(tmp_path, keychain=keychain_with(CHAIN_KEY))
    world.store.get(NAME)
    assert world.keychain.calls == [("get", "agentos", NAME)]


# SEC 12: production never reads .env


def test_sec_12_the_env_file_is_read_only_in_development_mode(tmp_path: Path) -> None:
    assert dotenv_path_for("production", tmp_path) is None
    assert dotenv_path_for("development", tmp_path) == tmp_path / ".env"


def test_sec_12_with_no_env_file_given_one_in_the_folder_is_never_opened(tmp_path: Path) -> None:
    world = World(
        tmp_path, dotenv_text=f"{NAME}={DOTENV_KEY}\n", dotenv_mode=0o000, use_dotenv=False
    )
    with pytest.raises(SecretNotFoundError):
        world.store.get(NAME)
    assert world.warnings == []


# SEC 10: names


@pytest.mark.parametrize(
    "name",
    ["", "anthropic_api_key", "1KEY", "_KEY", "A" * 65, "A B", "A;B", "A\x00B", "A-B", "../KEY"],
)
def test_sec_10_a_name_that_is_not_capital_letters_digits_and_underscores_is_refused_first(
    name: str, tmp_path: Path
) -> None:
    world = World(tmp_path, dotenv_text="X=1\n", dotenv_mode=0o000, keychain=keychain_with(KEY))
    with pytest.raises(SecretError) as caught:
        world.store.get(name)
    assert not isinstance(caught.value, SecretNotFoundError)
    assert world.keychain.calls == []
    assert world.warnings == []


# SEC 11: values that are not valid secrets

BAD_VALUES = ["short", " padded-key-0123456789 ", "bell\x07-key-0123456789", "tab\t-key-0123456789"]


@pytest.mark.parametrize("value", BAD_VALUES)
@pytest.mark.parametrize("source", ["environment", ".env", "keychain"])
def test_sec_11_a_value_that_is_not_a_valid_secret_names_the_secret_and_source_not_the_value(
    value: str, source: str, tmp_path: Path
) -> None:
    quoted = f'"{value}"' if value.strip() != value else value
    world = World(
        tmp_path,
        environ={NAME: value} if source == "environment" else {},
        dotenv_text=f"{NAME}={quoted}\n" if source == ".env" else None,
        keychain=keychain_with(value) if source == "keychain" else None,
    )
    with pytest.raises(SecretError) as caught:
        world.store.get(NAME)
    message = str(caught.value)
    assert not isinstance(caught.value, SecretNotFoundError)
    assert NAME in message
    assert source in message
    assert value.strip() not in message or len(value.strip()) < 4


def test_sec_11_a_bad_value_is_an_error_and_never_a_reason_to_look_in_the_next_source(
    tmp_path: Path,
) -> None:
    world = World(tmp_path, environ={NAME: "short"}, keychain=keychain_with(CHAIN_KEY))
    with pytest.raises(SecretError):
        world.store.get(NAME)
    assert world.keychain.calls == []


# SEC 13: the .env format

DOTENV_CASES = [
    (f"{NAME}=abc12345\n", "abc12345"),
    (f"export {NAME}=abc12345\n", "abc12345"),
    (f"  {NAME}  =  abc12345  \n", "abc12345"),
    (f'{NAME}="abc 12345"\n', "abc 12345"),
    (f"{NAME}='abc12345'\n", "abc12345"),
    (f"{NAME}=abc12345 # a comment\n", "abc12345"),
    (f"{NAME}=abc12345    # a comment\n", "abc12345"),
    (f"{NAME}=abc12345 # one # two\n", "abc12345"),
    (f"{NAME}=abc12345==\n", "abc12345=="),
    (f"{NAME}=a=b=c\n", "a=b=c"),
    (f'{NAME}=""\n', ""),
    (f"{NAME}=''\n", ""),
    (f'{NAME}="a"\n', "a"),
    (f'{NAME}="abc#12345"\n', "abc#12345"),
    (f"{NAME}=abc#12345\n", "abc#12345"),
    (f"# {NAME}=abc12345\n", None),
    (f"{NAME}=\n", ""),
    (f"A=1\n\n# note\n{NAME}=abc12345\nB=2\n", "abc12345"),
    (f"{NAME}=first\n{NAME}=second\n", "second"),
    (f"{NAME}X=abc12345\nX{NAME}=abc12345\n", None),
    (f"{NAME}=abc12345\r\n", "abc12345"),
    (f'{NAME}="abc12345\n', '"abc12345'),
    (f"{NAME}=$HOME\n", "$HOME"),
    (f"{NAME}=a\\nb\n", "a\\nb"),
    (f"{NAME}\n", None),
    ("", None),
]


@pytest.mark.parametrize(("text", "expected"), DOTENV_CASES)
def test_sec_13_the_env_format_is_plain_name_value_lines_with_no_expansion(
    text: str, expected: str | None
) -> None:
    assert read_dotenv_value(text, NAME) == expected


OTHER_LINES = st.lists(
    st.tuples(
        st.from_regex(r"[A-Z][A-Z0-9_]{0,12}", fullmatch=True).filter(lambda n: n != NAME),
        st.text(alphabet="abcdef0123456789-_", min_size=1, max_size=20),
    ),
    max_size=8,
)


@given(
    OTHER_LINES, st.text(alphabet="abcdef0123456789-_", min_size=8, max_size=20), st.integers(0, 8)
)
def test_sec_13_only_the_asked_for_name_is_ever_returned_wherever_it_sits(
    others: list[tuple[str, str]], wanted: str, at: int
) -> None:
    lines = [f"{key}={value}" for key, value in others]
    lines.insert(min(at, len(lines)), f"{NAME}={wanted}")
    assert read_dotenv_value("\n".join(lines), NAME) == wanted
    assert read_dotenv_value("\n".join(lines), "NOT_THERE") is None


@given(st.text(max_size=300))
def test_sec_13_any_text_gives_a_value_or_none_and_never_an_error(text: str) -> None:
    result = read_dotenv_value(text, NAME)
    assert result is None or isinstance(result, str)


# SEC 14: the .env file itself


def test_sec_14_a_private_env_file_is_read_without_a_warning(tmp_path: Path) -> None:
    world = World(tmp_path, dotenv_text=f"{NAME}={DOTENV_KEY}\n")
    assert world.store.get(NAME).reveal() == DOTENV_KEY
    assert world.warnings == []


def test_sec_14_a_missing_env_file_is_fine(tmp_path: Path) -> None:
    world = World(tmp_path, keychain=keychain_with(CHAIN_KEY))
    assert world.store.lookup(NAME)[1] == "keychain"
    assert world.warnings == []


def test_sec_14_an_env_file_other_users_can_read_is_used_with_one_warning(tmp_path: Path) -> None:
    world = World(tmp_path, dotenv_text=f"{NAME}={DOTENV_KEY}\nB=bbbbbbbb\n", dotenv_mode=0o644)
    assert world.store.get(NAME).reveal() == DOTENV_KEY
    assert world.store.get("B").reveal() == "bbbbbbbb"
    (warning,) = world.warnings
    assert str(world.dotenv) in warning
    assert "other users" in warning
    assert DOTENV_KEY not in warning


@pytest.mark.parametrize("kind", ["symlink", "directory"])
def test_sec_14_an_env_that_is_a_symlink_or_not_a_file_is_not_read_and_the_user_is_told(
    kind: str, tmp_path: Path
) -> None:
    real = tmp_path / "real.txt"
    real.write_text(f"{NAME}={DOTENV_KEY}\n")
    real.chmod(0o600)
    world = World(tmp_path, keychain=keychain_with(CHAIN_KEY))
    if kind == "symlink":
        world.dotenv.symlink_to(real)
    else:
        world.dotenv.mkdir()
    assert world.store.lookup(NAME)[1] == "keychain"
    (warning,) = world.warnings
    assert str(world.dotenv) in warning
    assert "not read" in warning


def test_sec_14_an_env_file_over_a_megabyte_is_not_read_and_the_user_is_told(
    tmp_path: Path,
) -> None:
    padding = "# " + "x" * 1024 * 1024 + "\n"
    world = World(
        tmp_path, dotenv_text=padding + f"{NAME}={DOTENV_KEY}\n", keychain=keychain_with(CHAIN_KEY)
    )
    assert world.store.lookup(NAME)[1] == "keychain"
    assert "not read" in world.warnings[0]


# SEC 15 and 16: the keychain failing or missing, and nothing found


def test_sec_15_a_machine_with_no_keychain_just_does_not_have_the_key_there(tmp_path: Path) -> None:
    world = World(tmp_path, keychain=FakeKeychain(absent=True))
    with pytest.raises(SecretNotFoundError):
        world.store.get(NAME)
    world = World(tmp_path, environ={NAME: ENV_KEY}, keychain=FakeKeychain(absent=True))
    assert world.store.get(NAME).reveal() == ENV_KEY


@pytest.mark.parametrize(
    "error", [KeyringLocked("locked"), RuntimeError("backend exploded"), OSError(13, "denied")]
)
def test_sec_15_any_other_keychain_failure_is_an_error_naming_the_secret_and_nothing_else(
    error: Exception, tmp_path: Path
) -> None:
    world = World(tmp_path, keychain=FakeKeychain(error=error))
    with pytest.raises(SecretError) as caught:
        world.store.get(NAME)
    assert not isinstance(caught.value, SecretNotFoundError)
    assert NAME in str(caught.value)
    assert str(error) not in str(caught.value)


def test_sec_16_a_missing_secret_is_reported_by_name_with_how_to_add_it(tmp_path: Path) -> None:
    world = World(tmp_path)
    with pytest.raises(SecretNotFoundError) as caught:
        world.store.get(NAME)
    assert NAME in str(caught.value)
    assert "agentos.cli.keys" in str(caught.value)


# Saving


def test_sec_save_a_key_is_saved_to_the_keychain_read_back_and_then_found(tmp_path: Path) -> None:
    world = World(tmp_path)
    assert world.store.save(NAME, Secret(KEY)) is True
    assert world.keychain.items == {(SERVICE, NAME): KEY}
    assert world.store.lookup(NAME)[1] == "keychain"


def test_sec_save_without_a_keychain_nothing_is_saved_and_the_answer_is_no(tmp_path: Path) -> None:
    world = World(tmp_path, keychain=FakeKeychain(absent=True))
    assert world.store.save(NAME, Secret(KEY)) is False


@pytest.mark.parametrize(
    "keychain",
    [FakeKeychain(error=KeyringLocked("locked")), FakeKeychain(corrupts=True)],
)
def test_sec_save_a_failing_or_untrustworthy_keychain_is_an_error_not_a_silent_success(
    keychain: FakeKeychain, tmp_path: Path
) -> None:
    world = World(tmp_path, keychain=keychain)
    with pytest.raises(SecretError) as caught:
        world.store.save(NAME, Secret(KEY))
    assert NAME in str(caught.value)
    assert KEY not in str(caught.value)


def test_sec_save_a_bad_name_is_refused(tmp_path: Path) -> None:
    world = World(tmp_path)
    with pytest.raises(SecretError):
        world.store.save("not a name", Secret(KEY))
    assert world.keychain.calls == []


# SEC 17: no leaks


@pytest.fixture(scope="module")
def shared_folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("leaks")


# A marker keeps a value from being a word that an error message may legitimately contain.
VALUES = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-_", min_size=4, max_size=36).map(
    lambda text: f"Zq9-{text}"
)


@given(value=VALUES)
def test_sec_17_no_error_warning_or_repr_ever_contains_the_secret_value(
    value: str, shared_folder: Path
) -> None:
    world = World(
        shared_folder,
        dotenv_text=f"OTHER_NAME={value}\n",
        dotenv_mode=0o644,
        keychain=FakeKeychain(error=RuntimeError(f"backend says {value}")),
    )
    seen = [*world.warnings]
    for name in (NAME, "OTHER_NAME"):
        try:
            seen.append(repr(world.store.get(name)))
        except SecretError as error:
            seen.append(str(error))
    seen.extend(world.warnings)
    assert len(seen) >= 3
    assert all(value not in text for text in seen)


def test_sec_14_an_env_file_of_exactly_a_megabyte_is_still_read(tmp_path: Path) -> None:
    line = f"{NAME}={DOTENV_KEY}\n"
    padding = "#" * (1024 * 1024 - len(line) - 1) + "\n"
    assert len((line + padding).encode()) == 1024 * 1024
    world = World(tmp_path, dotenv_text=line + padding)
    assert world.store.get(NAME).reveal() == DOTENV_KEY
    assert world.warnings == []


def test_sec_14_text_that_is_not_valid_utf8_does_not_stop_the_key_being_found(
    tmp_path: Path,
) -> None:
    world = World(tmp_path)
    world.dotenv.write_bytes(b"# caf\xe9 \xff\n" + f"{NAME}={DOTENV_KEY}\n".encode())
    world.dotenv.chmod(0o600)
    assert world.store.get(NAME).reveal() == DOTENV_KEY


def test_sec_14_an_env_that_is_a_named_pipe_is_not_read_and_never_blocks(tmp_path: Path) -> None:
    class Hung(Exception):
        pass

    def give_up(signum: int, frame: object) -> None:
        raise Hung

    world = World(tmp_path, keychain=keychain_with(CHAIN_KEY))
    os.mkfifo(world.dotenv, 0o600)
    signal.signal(signal.SIGALRM, give_up)
    signal.alarm(5)
    try:
        assert world.store.lookup(NAME)[1] == "keychain"
    finally:
        signal.alarm(0)
    assert "not read" in world.warnings[0]
