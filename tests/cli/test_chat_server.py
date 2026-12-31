"""Plain `agentos` starts the background server (docs/PLAN.md section 21, BGS 7 and 8)."""

from __future__ import annotations

import contextlib
import dataclasses
import os
import signal
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from agentos.cli import chat, daemon
from agentos.cli.chat import server_notice
from agentos.cli.commands import run_cli
from agentos.cli.daemon import DaemonError
from agentos.cli.runtime import Runtime
from agentos.cli.startup import Env, load_config
from tests.support.terminal import CONFIG, Terminal, configured

FAKE = Path(__file__).parents[1] / "support" / "fake_server.py"


@pytest.fixture(autouse=True)
def _no_leftover_server(tmp_path: Path) -> Iterator[None]:
    yield
    info = None
    with contextlib.suppress(DaemonError):
        info = daemon.running(tmp_path / ".agentos")
    if info is not None:
        os.kill(info.pid, signal.SIGKILL)


def _env(term: Terminal, mode: str = "ok") -> Env:
    command = [sys.executable, str(FAKE), str(term.agentos), mode]
    return dataclasses.replace(term.env(), server_command=command)


def _notice(term: Terminal, mode: str = "ok") -> str | None:
    env = _env(term, mode)
    return server_notice(env, load_config(term.agentos).server)


def test_bgs_7_chat_starts_the_server_and_says_it_keeps_running_until_stopped(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    notice = _notice(term)
    assert daemon.running(term.agentos) is not None
    assert notice is not None
    assert "http://127.0.0.1:8123" in notice
    assert "keeps running" in notice
    assert "agentos stop" in notice


def test_bgs_7_a_server_that_already_runs_is_left_alone(tmp_path: Path) -> None:
    term = configured(tmp_path)
    _notice(term)
    first = daemon.running(term.agentos)
    assert first is not None
    # A second start would fail with "early", so a changed pid or error shows a new start.
    notice = _notice(term, "early")
    after = daemon.running(term.agentos)
    assert after is not None
    assert after.pid == first.pid
    assert notice is not None
    assert "already running" in notice


def test_bgs_7_nothing_starts_when_start_with_chat_is_false(tmp_path: Path) -> None:
    term = configured(tmp_path, CONFIG + "[server]\nstart_with_chat = false\n")
    assert _notice(term) is None
    assert daemon.running(term.agentos) is None


@pytest.mark.parametrize("listen", ["192.168.1.5", "100.64.0.7"])
def test_bgs_7_a_listen_address_that_is_not_loopback_starts_nothing_and_points_to_serve(
    tmp_path: Path, listen: str
) -> None:
    term = configured(tmp_path, CONFIG + f'[server]\nlisten = "{listen}"\n')
    notice = _notice(term)
    assert notice is not None
    assert "agentos serve" in notice
    assert daemon.running(term.agentos) is None


def test_bgs_7_a_failed_start_is_a_notice_not_an_error(tmp_path: Path) -> None:
    term = configured(tmp_path)
    notice = _notice(term, "early")
    assert notice is not None
    assert "did not start" in notice
    assert daemon.running(term.agentos) is None


def test_bgs_7_the_chat_opens_with_the_notice_even_when_the_server_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    term = configured(tmp_path)
    seen: list[tuple[str, ...]] = []

    class Screen:
        tasks_run = 0

        def __init__(self, *, runtime: Runtime, **_rest: object) -> None:
            seen.append(runtime.notices)

        async def run_async(self) -> None:
            return None

    monkeypatch.setattr(chat, "ChatApp", Screen)
    assert run_cli([], _env(term, "early")) == 0
    assert any("did not start" in note for note in seen[0])


def test_bgs_7_the_chat_shows_the_server_notice_when_it_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    term = configured(tmp_path)
    seen: list[tuple[str, ...]] = []

    class Screen:
        tasks_run = 0

        def __init__(self, *, runtime: Runtime, **_rest: object) -> None:
            seen.append(runtime.notices)

        async def run_async(self) -> None:
            return None

    monkeypatch.setattr(chat, "ChatApp", Screen)
    assert run_cli([], _env(term)) == 0
    assert any("agentos stop" in note for note in seen[0])


def test_bgs_7_agentos_run_starts_no_server(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert run_cli(["run", "hello"], _env(term)) == 0
    assert daemon.running(term.agentos) is None
