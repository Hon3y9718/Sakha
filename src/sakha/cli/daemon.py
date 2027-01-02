"""The background server: one per Sakha home, held by a lock, run detached, stopped by signal."""

from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import os
import signal
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from sakha.core.escape import escape_for_display

PID_NAME = "server.pid"
LOG_NAME = "server.log"
START_WAIT_SECS = 15.0
STOP_WAIT_SECS = 10.0
TAIL_LINES = 50
_FAILURE_LINES = 10
_TAIL_BYTES = 1 << 20  # a log tail never reads more than the last megabyte
_POLL_SECS = 0.05


class DaemonError(Exception):
    """The background server could not be started, stopped or read. The message says why."""


@dataclass(frozen=True)
class ServerInfo:
    """Who holds the server lock and where it listens."""

    pid: int
    address: str
    port: int
    started: float  # seconds since the epoch
    version: str

    def uptime(self, now: float) -> float:
        return max(0.0, now - self.started)


def _open_private(path: Path, flags: int) -> int:
    """Opens (creating it 0600) a file in the home, refusing a link in its place."""
    try:
        return os.open(path, flags | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except OSError as error:
        raise _open_failed(path, error) from None


def _open_failed(path: Path, error: OSError) -> DaemonError:
    if error.errno == errno.ELOOP:
        return DaemonError(f"{path} is a link; refusing to use it")
    return DaemonError(f"cannot open {path}: {error.strerror}")


def _parse(raw: bytes) -> ServerInfo | None:
    try:
        data = json.loads(raw)
        return ServerInfo(
            int(data["pid"]),
            str(data["address"]),
            int(data["port"]),
            float(data["started"]),
            str(data["version"]),
        )
    except ValueError, KeyError, TypeError:
        return None


class ServerLock:
    """The OS lock on the pid file; held until `release` or the process ends."""

    def __init__(self, fd: int) -> None:
        self._fd = fd

    @classmethod
    def acquire(cls, home: Path) -> ServerLock:
        """Takes the lock; raises `DaemonError` naming the holder if a live server has it."""
        fd = _open_private(home / PID_NAME, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raw = os.pread(fd, 4096, 0)
            os.close(fd)
            info = _parse(raw)
            who = f"process {info.pid} on {info.address}:{info.port}" if info else "another process"
            raise DaemonError(f"a server is already running: {who}") from None
        os.ftruncate(fd, 0)  # whatever a dead server left is stale
        return cls(fd)

    def record(self, address: str, port: int, started: float, version: str) -> None:
        """Says who holds the lock; call once the server listens."""
        info = {
            "pid": os.getpid(),
            "address": address,
            "port": port,
            "started": started,
            "version": version,
        }
        os.ftruncate(self._fd, 0)
        os.pwrite(self._fd, json.dumps(info).encode(), 0)
        os.fsync(self._fd)

    def release(self) -> None:
        """Clears the record and lets go of the lock. The file stays."""
        os.ftruncate(self._fd, 0)
        os.close(self._fd)  # closing drops the lock


def running(home: Path) -> ServerInfo | None:
    """The server holding the lock, or None if nobody does (a stale file counts as nobody).

    Raises `DaemonError` if a process holds the lock but has not said who it is yet.
    """
    try:
        fd = os.open(home / PID_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise _open_failed(home / PID_NAME, error) from None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            info = _parse(os.pread(fd, 4096, 0))
            if info is None:
                raise DaemonError("a server holds the lock but is not ready yet") from None
            return info
        return None
    finally:
        os.close(fd)  # also drops the probe lock


def tail_log(home: Path, lines: int = TAIL_LINES) -> str:
    """The last `lines` lines of the server log, escaped for the terminal."""
    path = home / LOG_NAME
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        raise DaemonError(f"there is no server log yet at {path}") from None
    except OSError as error:
        raise _open_failed(path, error) from None
    with os.fdopen(fd, "rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        stream.seek(max(0, size - _TAIL_BYTES))
        text = stream.read().decode("utf-8", errors="replace")
    last = text.splitlines()[-lines:] if lines > 0 else []
    return "\n".join(escape_for_display(line) for line in last)


@dataclass(frozen=True)
class StartResult:
    info: ServerInfo
    already_running: bool


def start(
    home: Path,
    command: Sequence[str],
    *,
    wait_secs: float = START_WAIT_SECS,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> StartResult:
    """Starts `command` detached unless a server already runs; waits until it is ready.

    On failure no child is left running and the error carries the end of the log.
    """
    existing = running(home)
    if existing is not None:
        return StartResult(existing, already_running=True)
    log_fd = _open_private(home / LOG_NAME, os.O_WRONLY | os.O_APPEND)
    try:
        child = subprocess.Popen(
            list(command),
            stdin=subprocess.DEVNULL,
            stdout=log_fd,
            stderr=log_fd,
            start_new_session=True,
            close_fds=True,
        )
    except OSError as error:
        raise DaemonError(f"cannot start the server: {error.strerror}") from None
    finally:
        os.close(log_fd)
    deadline = clock() + wait_secs
    while True:
        code = child.poll()
        if code is not None:
            raise DaemonError(_failure(home, f"the server exited with status {code}"))
        try:
            info = running(home)
        except DaemonError:
            info = None
        if info is not None and info.pid == child.pid:
            return StartResult(info, already_running=False)
        if clock() >= deadline:
            _kill(child)
            raise DaemonError(_failure(home, f"the server was not ready after {wait_secs:g} s"))
        sleep(_POLL_SECS)


def _kill(child: subprocess.Popen[bytes]) -> None:
    """Ends a child we started, and anything it started in its own session."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(child.pid, sig)
        except ProcessLookupError:
            break
        try:
            child.wait(timeout=2)
            break
        except subprocess.TimeoutExpired:
            continue


def _failure(home: Path, reason: str) -> str:
    try:
        tail = tail_log(home, _FAILURE_LINES)
    except DaemonError:
        tail = ""
    return f"{reason}\n{tail}" if tail else reason


def stop(
    home: Path,
    *,
    wait_secs: float = STOP_WAIT_SECS,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> ServerInfo | None:
    """Stops the server that holds the lock; returns it, or None if none was running.

    Only the process named by a held lock is signalled. Raises `DaemonError` if it is still
    running when the wait ends.
    """
    info = running(home)
    if info is None:
        return None
    with contextlib.suppress(ProcessLookupError):
        os.kill(info.pid, signal.SIGTERM)
    deadline = clock() + wait_secs
    while _still_running(home):
        if clock() >= deadline:
            raise DaemonError(f"process {info.pid} did not stop within {wait_secs:g} s")
        sleep(_POLL_SECS)
    return info


def _still_running(home: Path) -> bool:
    try:
        return running(home) is not None
    except DaemonError:
        return (
            True  # a server that is shutting down clears its record just before it drops the lock
        )
