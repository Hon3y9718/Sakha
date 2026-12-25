"""The serve, stop and status commands (docs/PLAN.md section 21, BGS 1 to 6)."""

from __future__ import annotations

import contextlib
import dataclasses
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from agentos.cli import daemon
from agentos.cli.commands import run_cli
from agentos.cli.daemon import DaemonError, ServerLock
from agentos.cli.home import DATABASE_NAME
from agentos.cli.serve import serve_background
from agentos.cli.startup import Env
from agentos.core.secrets import Redactor
from agentos.store.audit import SqliteAuditLog
from tests.support.terminal import KEY, Terminal, configured

FAKE = Path(__file__).parents[1] / "support" / "fake_server.py"
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _no_leftover_server(tmp_path: Path) -> Iterator[None]:
    yield
    info = None
    with contextlib.suppress(DaemonError):
        info = daemon.running(tmp_path / ".agentos")
    if info is not None:
        os.kill(info.pid, signal.SIGKILL)


def _fake(term: Terminal, mode: str = "ok") -> Env:
    command = [sys.executable, str(FAKE), str(term.agentos), mode]
    return dataclasses.replace(term.env(), server_command=command)


def run_cli_with(env: Env, *argv: str) -> int:
    return run_cli(argv, env)


def test_bgs_1_serve_starts_the_server_and_says_where_how_to_stop_and_pair(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path)
    assert run_cli_with(_fake(term), "serve") == 0
    info = daemon.running(term.agentos)
    assert info is not None
    text = "\n".join(term.out)
    assert "http://127.0.0.1:8123" in text
    assert str(info.pid) in text
    assert "agentos stop" in text
    assert "agentos devices add NAME --kind device" in text
    assert term.err == []


def test_bgs_1_a_server_that_fails_to_start_gives_the_reason_and_the_log_end(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path)
    assert run_cli_with(_fake(term, "early"), "serve") == 1
    text = "\n".join(term.err)
    assert "exited with status 3" in text
    assert "out line" in text
    assert term.out == []
    assert daemon.running(term.agentos) is None


def test_bgs_1_a_listen_address_that_is_not_allowed_starts_nothing(tmp_path: Path) -> None:
    term = configured(tmp_path, 'model = "openai:gpt-test"\n[server]\nlisten = "8.8.8.8"\n')
    assert run_cli_with(_fake(term), "serve") == 2
    assert "listen" in "\n".join(term.err)
    assert not (term.agentos / daemon.LOG_NAME).exists()


def test_bgs_1_it_will_not_start_as_root(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert serve_background(_fake(term), 0) == 1
    assert "root" in "\n".join(term.err)
    assert not (term.agentos / daemon.LOG_NAME).exists()


def test_bgs_2_a_second_serve_says_one_is_running_and_starts_nothing(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    env = _fake(term)
    assert run_cli_with(env, "serve") == 0
    info = daemon.running(term.agentos)
    assert info is not None
    term.out.clear()
    assert run_cli_with(env, "serve") == 0
    text = "\n".join(term.out)
    assert "already running" in text
    assert str(info.pid) in text
    assert "http://127.0.0.1:8123" in text
    assert daemon.running(term.agentos) == info


def test_bgs_2_a_foreground_server_refuses_while_another_runs(tmp_path: Path) -> None:
    term = configured(tmp_path)
    lock = ServerLock.acquire(term.agentos)
    lock.record("127.0.0.1", 8123, time.time(), "9.9")
    try:
        assert run_cli(["serve", "--foreground"], term.env()) == 1
    finally:
        lock.release()
    text = "\n".join(term.err)
    assert str(os.getpid()) in text
    assert "127.0.0.1:8123" in text


def test_bgs_3_stop_stops_the_server_and_records_it(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    env = _fake(term)
    assert run_cli_with(env, "serve") == 0
    info = daemon.running(term.agentos)
    assert info is not None
    term.out.clear()
    assert run_cli_with(env, "stop") == 0
    assert term.out == ["stopped"]
    assert daemon.running(term.agentos) is None
    audit = SqliteAuditLog(term.agentos / DATABASE_NAME, Redactor([]))
    try:
        events = [e for e in audit.without_task() if e.kind == "server_stopped"]
    finally:
        audit.close()
    assert [(e.actor.kind, e.actor.name, e.detail) for e in events] == [
        ("user", "console", {"pid": info.pid})
    ]


def test_bgs_3_stop_with_nothing_running_says_so_and_succeeds(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert run_cli_with(_fake(term), "stop") == 0
    assert term.out == ["not running"]


def test_bgs_4_status_gives_pid_address_uptime_and_version_while_running(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path)
    env = _fake(term)
    assert run_cli_with(env, "serve") == 0
    info = daemon.running(term.agentos)
    assert info is not None
    term.out.clear()
    assert run_cli_with(env, "status") == 0
    text = "\n".join(term.out)
    assert str(info.pid) in text
    assert "http://127.0.0.1:8123" in text
    assert "9.9" in text
    assert "up " in text


def test_bgs_4_status_says_not_running_and_exits_1(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert run_cli_with(_fake(term), "status") == 1
    assert term.out == ["not running"]


def test_bgs_5_logs_prints_the_server_output_escaped(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    env = _fake(term)
    assert run_cli_with(env, "serve") == 0
    term.out.clear()
    assert run_cli_with(env, "serve", "--logs") == 0
    text = "\n".join(term.out)
    assert "out line" in text
    assert "\x1b" not in text


def test_bgs_5_logs_with_no_log_says_so_and_exits_1(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert run_cli_with(_fake(term), "serve", "--logs") == 1
    assert "no server log" in "\n".join(term.err)


@pytest.mark.parametrize(
    "argv",
    [["serve", "--bogus"], ["serve", "--logs", "--foreground"], ["stop", "now"], ["status", "x"]],
)
def test_bgs_wrong_arguments_get_one_line_and_that_commands_usage(
    argv: list[str], tmp_path: Path
) -> None:
    term = Terminal(tmp_path)
    assert term.run(*argv) == 2
    assert term.out == []
    assert argv[0] in term.err[-1]
    assert not term.err[0].startswith("usage:")


def test_bgs_6_foreground_serve_takes_the_lock_and_records_where_it_listens(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    (tmp_path / "work").mkdir()
    home.mkdir(mode=0o700)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = int(probe.getsockname()[1])
    config = home / "config.toml"
    config.write_text(
        f'model = "openai:gpt-test"\n[files]\nallowed = ["{tmp_path / "work"}"]\n'
        f"[shell]\nenabled = false\n[server]\nport = {port}\n"
    )
    config.chmod(0o600)
    environ = {**os.environ, "AGENTOS_HOME": str(home), "OPENAI_API_KEY": KEY}
    environ["PYTHONPATH"] = str(ROOT / "src")

    def agentos(*argv: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "agentos.cli", *argv],
            cwd=tmp_path,
            env=environ,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    try:
        started = agentos("serve")
        assert started.returncode == 0, started.stderr
        assert f"http://127.0.0.1:{port}" in started.stdout
        assert httpx.get(f"http://127.0.0.1:{port}/", timeout=5).status_code == 200
        status = agentos("status")
        assert status.returncode == 0
        assert f"http://127.0.0.1:{port}" in status.stdout
        stopped = agentos("stop")
        assert stopped.returncode == 0
        assert stopped.stdout.strip() == "stopped"
        assert agentos("status").returncode == 1
    finally:
        with contextlib.suppress(DaemonError):
            info = daemon.running(home)
            if info is not None:
                os.kill(info.pid, signal.SIGKILL)
