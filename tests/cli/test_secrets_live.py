"""The secret store on the real keychain (docs/PLAN.md, SEC 18). Run with `-m live`."""

import contextlib
import uuid
from collections.abc import Iterator
from pathlib import Path

import keyring
import pytest
from keyring.errors import PasswordDeleteError

from agentos.cli.secrets import LayeredSecretStore
from agentos.core.secrets import Secret, SecretNotFoundError

pytestmark = pytest.mark.live

KEY = "sk-live-test-0123456789abcdef"


@pytest.fixture
def throwaway() -> Iterator[tuple[str, str]]:
    """A service and a name that exist only for this test, removed afterwards."""
    suffix = uuid.uuid4().hex
    service, name = f"agentos-test-{suffix}", f"AGENTOS_TEST_{suffix.upper()}"
    yield service, name
    with contextlib.suppress(PasswordDeleteError):  # already removed by the test itself
        keyring.delete_password(service, name)


def test_sec_18_live_a_key_is_saved_found_and_read_back_exactly_in_the_real_keychain(
    throwaway: tuple[str, str], tmp_path: Path
) -> None:
    service, name = throwaway
    warnings: list[str] = []
    store = LayeredSecretStore(
        environ={}, dotenv=None, keychain=keyring, warn=warnings.append, service=service
    )
    with pytest.raises(SecretNotFoundError):
        store.get(name)
    assert store.save(name, Secret(KEY)) is True
    secret, source = store.lookup(name)
    assert (secret.reveal(), source) == (KEY, "keychain")
    assert keyring.get_password(service, name) == KEY
    assert warnings == []
    keyring.delete_password(service, name)  # and it leaves nothing behind
    assert keyring.get_password(service, name) is None
