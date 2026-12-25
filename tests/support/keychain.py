"""An in-memory keychain with the same two calls as the `keyring` package, for tests."""

from collections.abc import Mapping

from keyring.errors import NoKeyringError


class FakeKeychain:
    """Holds passwords in memory; can pretend to be absent, to fail, or to store the wrong value."""

    def __init__(
        self,
        items: Mapping[tuple[str, str], str] | None = None,
        *,
        absent: bool = False,
        error: Exception | None = None,
        corrupts: bool = False,
    ) -> None:
        self.items = dict(items or {})
        self.calls: list[tuple[str, str, str]] = []  # (what, service, username)
        self._absent = absent
        self._error = error
        self._corrupts = corrupts

    def _check(self) -> None:
        if self._absent:
            raise NoKeyringError("no keychain here")
        if self._error is not None:
            raise self._error

    def get_password(self, service: str, username: str, /) -> str | None:
        self.calls.append(("get", service, username))
        self._check()
        return self.items.get((service, username))

    def set_password(self, service: str, username: str, password: str, /) -> None:
        self.calls.append(("set", service, username))
        self._check()
        self.items[(service, username)] = password + "x" if self._corrupts else password

    def delete_password(self, service: str, username: str, /) -> None:
        self.calls.append(("delete", service, username))
        self._check()
        self.items.pop((service, username), None)
