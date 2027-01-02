"""Background server: one per home, started detached, stopped only through its lock (BGS 1 to 5)."""

from __future__ import annotations

import contextlib
import os
import signal
import stat
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from sakha.cli import daemon
from sakha.cli.daemon import DaemonError, ServerLock

FAKE = Path(__file__).parents[1] / "support" / "fake_server.py"


def _command(home: Path, mode: str = "ok") -> list[str]:
    return [sys.executable, str(FAKE), str(home), mode]


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _gone(pid: int) -> bool:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            done, _ = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            return not _alive(pid)
        if done:
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Path]:
    folder = tmp_path / "home"
    folder.mkdir(mode=0o700)
    yield folder
    info = None
    with contextlib.suppress(DaemonError):
        info = daemon.running(folder)
    if info is not None:
        os.kill(info.pid, signal.SIGKILL)


def test_bgs_1_start_returns_address_and_pid_of_a_detached_server(home: Path) -> None:
    result = daemon.start(home, _command(home))
    assert not result.already_running
    assert (result.info.address, result.info.port, result.info.version) == (
        "127.0.0.1",
        8123,
        "9.9",
    )
    assert os.getsid(result.info.pid) == result.info.pid  # its own session, no terminal
    assert os.getsid(result.info.pid) != os.getsid(0)
    daemon.stop(home)


def test_bgs_1_server_output_goes_to_a_private_log(home: Path) -> None:
    daemon.start(home, _command(home))
    tail = daemon.tail_log(home)
    assert "out line" in tail
    assert "err \\u{001B}[31mline" in tail
    assert stat.S_IMODE((home / daemon.LOG_NAME).stat().st_mode) == 0o600
    daemon.stop(home)


def test_bgs_1_child_that_exits_early_reports_status_and_log_end(home: Path) -> None:
    with pytest.raises(DaemonError) as caught:
        daemon.start(home, _command(home, "early"))
    message = str(caught.value)
    assert "status 3" in message
    assert "out line" in message
    assert "\x1b" not in message


def test_bgs_1_child_never_ready_is_killed_and_reported(home: Path) -> None:
    with pytest.raises(DaemonError, match="not ready after 1 s") as caught:
        daemon.start(home, _command(home, "never"), wait_secs=1)
    pid = int(str(caught.value).split("out line ")[1].split()[0])
    assert _gone(pid)


def test_bgs_2_second_start_starts_nothing_and_names_the_first(home: Path) -> None:
    first = daemon.start(home, _command(home))
    second = daemon.start(home, _command(home))
    assert second.already_running
    assert second.info.pid == first.info.pid
    daemon.stop(home)


def test_bgs_2_second_lock_fails_naming_the_holder(home: Path) -> None:
    result = daemon.start(home, _command(home))
    with pytest.raises(DaemonError, match=f"process {result.info.pid} on 127.0.0.1:8123"):
        ServerLock.acquire(home)
    daemon.stop(home)


def test_bgs_2_stale_file_nobody_holds_is_taken_over(home: Path) -> None:
    (home / daemon.PID_NAME).write_text('{"pid": 1, "address": "x", "port": 1}')
    assert daemon.running(home) is None
    lock = ServerLock.acquire(home)
    lock.record("127.0.0.1", 9000, time.time(), "1.0")
    info = daemon.running(home)
    assert info is not None
    assert (info.pid, info.port) == (os.getpid(), 9000)
    lock.release()
    assert daemon.running(home) is None


def test_bgs_3_stop_ends_the_server_and_frees_the_lock(home: Path) -> None:
    started = daemon.start(home, _command(home))
    stopped = daemon.stop(home)
    assert stopped is not None
    assert stopped.pid == started.info.pid
    assert _gone(started.info.pid)
    daemon.ServerLock.acquire(home).release()  # free again


def test_bgs_3_stop_with_nothing_running_says_so(home: Path) -> None:
    assert daemon.stop(home) is None


def test_bgs_3_stop_never_signals_an_unrelated_pid_in_a_stale_file(home: Path) -> None:
    bystander = subprocess.Popen(["sleep", "30"])
    try:
        record = f'{{"pid": {bystander.pid}, "address": "127.0.0.1", "port": 1, '
        (home / daemon.PID_NAME).write_text(record + '"started": 1, "version": "1"}')
        assert daemon.stop(home) is None
        time.sleep(0.2)
        assert bystander.poll() is None  # still running
    finally:
        bystander.kill()
        bystander.wait()


def test_bgs_3_stop_reports_a_server_that_will_not_stop(home: Path) -> None:
    lock = ServerLock.acquire(home)  # held by this process, which ignores the signal
    lock.record("127.0.0.1", 1, time.time(), "1")
    previous = signal.signal(signal.SIGTERM, signal.SIG_IGN)
    try:
        with pytest.raises(DaemonError, match=r"did not stop within 0\.3 s"):
            daemon.stop(home, wait_secs=0.3)
    finally:
        signal.signal(signal.SIGTERM, previous)
        lock.release()


def test_bgs_3_stop_waits_out_a_server_that_clears_its_record_while_shutting_down(
    home: Path,
) -> None:
    lock = ServerLock.acquire(home)
    lock.record("127.0.0.1", 1, time.time(), "1")
    steps = iter([lambda: os.truncate(home / daemon.PID_NAME, 0), lock.release])
    previous = signal.signal(signal.SIGTERM, signal.SIG_IGN)
    try:
        stopped = daemon.stop(home, wait_secs=5, sleep=lambda _secs: next(steps)())
    finally:
        signal.signal(signal.SIGTERM, previous)
    assert stopped is not None
    assert stopped.pid == os.getpid()


def test_bgs_4_running_gives_pid_address_port_uptime_and_version(home: Path) -> None:
    started = daemon.start(home, _command(home))
    info = daemon.running(home)
    assert info is not None
    assert info.pid == started.info.pid
    assert info.uptime(info.started + 90) == 90
    assert info.uptime(info.started - 5) == 0
    daemon.stop(home)


def test_bgs_4_nothing_running_gives_none(home: Path) -> None:
    assert daemon.running(home) is None


def test_bgs_5_log_tail_gives_the_last_lines_and_escapes_control_characters(home: Path) -> None:
    lines = [f"line {n}" for n in range(60)]
    lines[59] = "bad \x1b[2J \u202e end"
    (home / daemon.LOG_NAME).write_text("\n".join(lines) + "\n")
    tail = daemon.tail_log(home).split("\n")
    assert len(tail) == 50
    assert tail[0] == "line 10"
    assert tail[-1] == "bad \\u{001B}[2J \\u{202E} end"
    assert daemon.tail_log(home, 2).split("\n") == ["line 58", tail[-1]]


def test_bgs_5_missing_log_says_so(home: Path) -> None:
    with pytest.raises(DaemonError, match="no server log"):
        daemon.tail_log(home)


def test_bgs_1_pid_file_is_private(home: Path) -> None:
    lock = ServerLock.acquire(home)
    assert stat.S_IMODE((home / daemon.PID_NAME).stat().st_mode) == 0o600
    lock.release()


@pytest.mark.parametrize("name", [daemon.PID_NAME, daemon.LOG_NAME])
def test_bgs_1_a_link_in_place_of_a_server_file_is_refused(home: Path, name: str) -> None:
    target = home.parent / "elsewhere"
    target.write_text("keep")
    (home / name).symlink_to(target)
    with pytest.raises(DaemonError, match="link"):
        daemon.start(home, _command(home))
    with pytest.raises(DaemonError):
        daemon.tail_log(home) if name == daemon.LOG_NAME else daemon.running(home)
    assert target.read_text() == "keep"
