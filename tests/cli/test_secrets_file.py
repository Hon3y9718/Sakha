"""Acceptance tests for the key file used where there is no keychain (PLAN SET 11)."""

import os
import stat
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.secrets import LayeredSecretStore
from agentos.core.secrets import Secret, SecretError, SecretNotFoundError
from tests.support.keychain import FakeKeychain

KEY = Secret("sk-file-key-0123456789")
OTHER = Secret("sk-other-key-9876543210")


def store(
    path: Path, warnings: list[str] | None = None, *, keychain: FakeKeychain | None = None
) -> LayeredSecretStore:
    return LayeredSecretStore(
        environ={},
        dotenv=None,
        keychain=keychain or FakeKeychain(absent=True),
        warn=(warnings if warnings is not None else []).append,
        key_file=path,
    )


def test_set_11_with_no_keychain_the_key_is_saved_in_a_private_file_and_found_again(
    tmp_path: Path,
) -> None:
    path = tmp_path / "home" / "keys.env"
    assert store(path).save("OPENAI_API_KEY", KEY) is True
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    secret, source = store(path).lookup("OPENAI_API_KEY")
    assert secret.reveal() == KEY.reveal()
    assert source == "key file"
    assert not [p for p in path.parent.iterdir() if p != path]  # no temporary file left


def test_set_11_a_second_key_keeps_the_first_and_a_new_value_replaces_the_old(
    tmp_path: Path,
) -> None:
    path = tmp_path / "keys.env"
    s = store(path)
    s.save("OPENAI_API_KEY", KEY)
    s.save("GROQ_API_KEY", OTHER)
    s.save("OPENAI_API_KEY", OTHER)
    assert s.lookup("OPENAI_API_KEY")[0].reveal() == OTHER.reveal()
    assert s.lookup("GROQ_API_KEY")[0].reveal() == OTHER.reveal()


@given(
    value=st.text(
        alphabet=st.characters(codec="utf-8", exclude_categories=["C", "Z"]),
        min_size=8,
        max_size=40,
    ).filter(lambda text: text == text.strip())
)
def test_set_11_any_valid_key_value_is_read_back_exactly(value: str) -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "keys.env"
        store(path).save("OPENAI_API_KEY", Secret(value))
        assert store(path).get("OPENAI_API_KEY").reveal() == value


def test_set_11_the_keychain_is_used_when_there_is_one_and_the_file_is_not_written(
    tmp_path: Path,
) -> None:
    path = tmp_path / "keys.env"
    assert store(path, keychain=FakeKeychain()).save("OPENAI_API_KEY", KEY) is True
    assert not path.exists()


def test_set_11_the_keychain_is_looked_at_before_the_file(tmp_path: Path) -> None:
    path = tmp_path / "keys.env"
    store(path).save("OPENAI_API_KEY", KEY)
    keychain = FakeKeychain({("agentos", "OPENAI_API_KEY"): OTHER.reveal()})
    secret, source = store(path, keychain=keychain).lookup("OPENAI_API_KEY")
    assert (secret.reveal(), source) == (OTHER.reveal(), "keychain")


def test_set_11_a_file_other_users_can_read_is_ignored_with_a_warning(tmp_path: Path) -> None:
    path = tmp_path / "keys.env"
    store(path).save("OPENAI_API_KEY", KEY)
    os.chmod(path, 0o644)
    warnings: list[str] = []
    with pytest.raises(SecretNotFoundError):
        store(path, warnings).get("OPENAI_API_KEY")
    assert warnings
    assert KEY.reveal() not in "".join(warnings)


def test_set_11_a_file_other_users_can_read_is_not_written_to(tmp_path: Path) -> None:
    path = tmp_path / "keys.env"
    store(path).save("OPENAI_API_KEY", KEY)
    os.chmod(path, 0o640)
    with pytest.raises(SecretError, match="chmod 600"):
        store(path).save("GROQ_API_KEY", OTHER)


def test_set_11_a_link_is_never_followed_for_reading_or_writing(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    target.write_text(f"OPENAI_API_KEY={KEY.reveal()}\n")
    target.chmod(0o600)
    path = tmp_path / "keys.env"
    path.symlink_to(target)
    warnings: list[str] = []
    with pytest.raises(SecretNotFoundError):
        store(path, warnings).get("OPENAI_API_KEY")
    assert warnings
    with pytest.raises(SecretError):
        store(path).save("GROQ_API_KEY", OTHER)
    assert target.read_text() == f"OPENAI_API_KEY={KEY.reveal()}\n"


def test_set_11_a_failed_write_leaves_the_old_file_and_no_temporary_file(
    tmp_path: Path,
) -> None:
    path = tmp_path / "keys.env"
    store(path).save("OPENAI_API_KEY", KEY)
    before = path.read_text()
    tmp_path.chmod(0o500)
    try:
        with pytest.raises(SecretError):
            store(path).save("GROQ_API_KEY", OTHER)
    finally:
        tmp_path.chmod(0o700)
    assert path.read_text() == before
    assert [p.name for p in tmp_path.iterdir()] == ["keys.env"]


def test_set_11_without_a_keychain_or_a_key_file_save_returns_false(tmp_path: Path) -> None:
    plain = LayeredSecretStore(
        environ={}, dotenv=None, keychain=FakeKeychain(absent=True), warn=print
    )
    assert plain.save("OPENAI_API_KEY", KEY) is False


def test_set_11_the_folder_for_the_key_file_is_created_private(tmp_path: Path) -> None:
    path = tmp_path / "a" / "b" / "keys.env"
    store(path).save("OPENAI_API_KEY", KEY)
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_set_11_a_key_file_that_is_far_too_big_is_ignored_with_a_warning(tmp_path: Path) -> None:
    path = tmp_path / "keys.env"
    path.write_text(f"OPENAI_API_KEY={KEY.reveal()}\n" + "#" * (1024 * 1024))
    path.chmod(0o600)
    warnings: list[str] = []
    with pytest.raises(SecretNotFoundError):
        store(path, warnings).get("OPENAI_API_KEY")
    assert warnings
