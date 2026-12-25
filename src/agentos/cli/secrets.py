"""Where AgentOS finds API keys: the environment, a development `.env`, then the keychain."""

from __future__ import annotations

import os
import re
import stat
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Literal, Protocol

from keyring.errors import NoKeyringError

from agentos.core.secrets import Secret, SecretError, SecretNotFoundError

SERVICE = "agentos"
MAX_DOTENV_BYTES = 1024 * 1024
KEY_FILE_NAME = "keys.env"
_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,63}")


class Keychain(Protocol):
    """The three calls of the `keyring` package that AgentOS uses."""

    def get_password(self, service: str, username: str, /) -> str | None: ...

    def set_password(self, service: str, username: str, password: str, /) -> None: ...

    def delete_password(self, service: str, username: str, /) -> None: ...


def dotenv_path_for(mode: Literal["production", "development"], folder: Path) -> Path | None:
    """The `.env` file to read: the one in `folder` in development, none in production."""
    return folder / ".env" if mode == "development" else None


def read_dotenv_value(text: str, name: str) -> str | None:
    """The value `name` is given in `.env` text (the last one if repeated), or None.

    Plain `NAME=value` lines only: nothing is expanded and nothing but `name` is looked at.
    """
    found = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = line.removeprefix("export ").lstrip()
        key, equals, value = line.partition("=")
        if equals and key.strip() == name:
            found = _unquoted(value.strip())
    return found


def _unquoted(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value.split(" #", 1)[0].rstrip()  # an unquoted value ends at a ` #` comment


def _check_name(name: str) -> None:
    if not _NAME.fullmatch(name):
        raise SecretError("a secret name must be 1 to 64 capital letters, digits or _")


def _secret(name: str, value: str, source: str) -> Secret:
    try:
        return Secret(value)
    except SecretError as error:
        raise SecretError(f"{name} (from {source}): {error}") from None


class LayeredSecretStore:
    """Finds a secret in this run's typed key, the environment, `.env`, the keychain, a key file."""

    def __init__(
        self,
        *,
        environ: Mapping[str, str],
        dotenv: Path | None,
        keychain: Keychain,
        warn: Callable[[str], None],
        service: str = SERVICE,
        key_file: Path | None = None,
    ) -> None:
        self._environ = environ
        self._dotenv = dotenv
        self._keychain = keychain
        self._warn = warn
        self._service = service
        self._key_file = key_file
        self._session: dict[str, Secret] = {}
        self._warned: set[str] = set()

    def get(self, name: str) -> Secret:
        """The secret called `name`; raises `SecretNotFoundError` if no source has it."""
        return self.lookup(name)[0]

    def lookup(self, name: str) -> tuple[Secret, str]:
        """Like `get`, with where it came from: "this run", "environment", ".env", "keychain"."""
        _check_name(name)
        if (typed := self._session.get(name)) is not None:
            return typed, "this run"
        for source, read in (
            ("environment", self._environ.get),
            (".env", self._from_dotenv),
            ("keychain", self._from_keychain),
            ("key file", self._from_key_file),
        ):
            if value := read(name):
                return _secret(name, value, source), source
        raise SecretNotFoundError(
            f"{name} was not found. To add it, run: uv run python -m agentos.cli.keys"
        )

    def save(self, name: str, secret: Secret) -> bool:
        """Saves to the keychain, or the key file if there is no keychain; False if neither."""
        _check_name(name)
        try:
            self._keychain.set_password(self._service, name, secret.reveal())
            stored = self._keychain.get_password(self._service, name)
        except NoKeyringError:
            if self._key_file is None:
                return False
            self._save_to_key_file(name, secret)
            return True
        except Exception:  # noqa: BLE001 - the backend's own text is not shown, it may be anything
            raise SecretError(f"{name}: the keychain could not be written") from None
        if stored != secret.reveal():
            raise SecretError(f"{name}: the keychain did not keep the value it was given")
        return True

    def remember(self, name: str, secret: Secret) -> None:
        """Keeps a secret in memory for this run, ahead of every other source."""
        _check_name(name)
        self._session[name] = secret

    def _from_keychain(self, name: str) -> str | None:
        try:
            return self._keychain.get_password(self._service, name)
        except NoKeyringError:
            return None  # a machine with no keychain simply does not have the key there
        except Exception:  # noqa: BLE001 - the backend's own text is not shown, it may be anything
            raise SecretError(f"{name}: the keychain could not be read") from None

    def _warn_once(self, message: str) -> None:
        if message not in self._warned:
            self._warned.add(message)
            self._warn(message)

    def _from_dotenv(self, name: str) -> str | None:
        path = self._dotenv
        if path is None:
            return None
        try:
            # No symlink is followed; the file's kind and mode are read from the open handle.
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        except OSError:
            self._warn_once(f"{path} was not read: it is a symlink or cannot be opened")
            return None
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_DOTENV_BYTES:
                self._warn_once(f"{path} was not read: it is not a regular file under 1 MiB")
                return None
            if info.st_mode & 0o077:
                self._warn_once(f"{path} can be read by other users: run chmod 600 on it")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                data = stream.read(MAX_DOTENV_BYTES + 1)
        finally:
            os.close(fd)
        return read_dotenv_value(data.decode("utf-8", errors="replace"), name)

    def _read_key_file(self, path: Path) -> dict[str, str]:
        """The saved `NAME=value` lines; `SecretError` if the file is a link or not private."""
        try:
            # No symlink is followed; the file's kind and mode are read from the open handle.
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        except FileNotFoundError:
            return {}
        except OSError:
            raise SecretError(f"{path} was not used: it is a link or cannot be opened") from None
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_DOTENV_BYTES:
                raise SecretError(f"{path} was not used: it is not a regular file under 1 MiB")
            if info.st_mode & 0o077:
                raise SecretError(f"{path} was not used: others can read it, run chmod 600 on it")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                data = stream.read().decode("utf-8", errors="replace")
        finally:
            os.close(fd)
        pairs = (line.partition("=") for line in data.split("\n"))
        return {key: value for key, equals, value in pairs if equals}

    def _from_key_file(self, name: str) -> str | None:
        if self._key_file is None:
            return None
        try:
            return self._read_key_file(self._key_file).get(name)
        except SecretError as error:
            self._warn_once(str(error))
            return None

    def _save_to_key_file(self, name: str, secret: Secret) -> None:
        path = self._key_file
        assert path is not None
        entries = {**self._read_key_file(path), name: secret.reveal()}
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".keys-")  # mode 0600
        except OSError:
            raise SecretError(f"{name}: the key file could not be written") from None
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                out.write("".join(f"{key}={value}\n" for key, value in entries.items()))
                out.flush()
                os.fsync(out.fileno())
            os.replace(temporary, path)
        except OSError:
            raise SecretError(f"{name}: the key file could not be written") from None
        finally:
            Path(temporary).unlink(missing_ok=True)
