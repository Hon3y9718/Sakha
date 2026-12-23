"""Every voice test runs with network sockets blocked."""

import pytest

from tests.support.voice import block_network


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:  # pyright: ignore[reportUnusedFunction]
    block_network(monkeypatch)
