"""Acceptance tests for a program kept running in the sandbox (docs/PLAN.md, CONN 7 and 10)."""

import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

from agentos.tools.runner import RunnerClient, RunnerError, RunnerSession, SessionRequest
from tests.tools.test_runner import CONFIG, ENV, FAKE, assert_all_gone, pids, refuse

SCRATCH = {"PATH": "/usr/bin", "HOME": "/nonexistent/h", "TMPDIR": "/nonexistent/t"}


def client(scenario: str, pidfile: Path, *, grace_secs: float = 2.0) -> RunnerClient:
    return RunnerClient([sys.executable, FAKE, scenario, str(pidfile)], ENV, grace_secs=grace_secs)


def program(*argv: str) -> SessionRequest:
    return SessionRequest(
        "session-1", argv or ("server", "--stdio"), "/nonexistent/cwd", SCRATCH, CONFIG
    )


async def open_session(scenario: str, pidfile: Path, *, grace_secs: float = 2.0) -> RunnerSession:
    return await client(scenario, pidfile, grace_secs=grace_secs).open_session(
        program(), on_domain=refuse
    )


async def collect(session: RunnerSession) -> list[str]:
    return [line async for line in session.lines()]


async def take(session: RunnerSession, count: int) -> list[str]:
    """The next `count` lines, leaving the session running."""
    lines = session.lines()
    return [await anext(lines) for _ in range(count)]


def test_conn_7_lines_go_in_and_come_out_in_order_and_the_program_runs_as_an_argument_list(
    tmp_path: Path,
) -> None:
    async def scenario() -> tuple[list[str], int | None]:
        session = await client("session_echo", tmp_path / "pids").open_session(
            program("srv", "a b; rm -rf /", "$HOME"), on_domain=refuse
        )
        for number in range(5):
            await session.send(f"message {number}")
        seen = await take(session, 5)
        end = await session.stop()
        return seen, end.code

    seen, code = asyncio.run(scenario())
    assert seen == [f"echo:message {number}" for number in range(5)]
    assert code == 0
    argv = next(
        json.loads(line.split(" ", 1)[1])
        for line in (tmp_path / "pids").read_text().splitlines()
        if line.startswith("argv")
    )
    assert argv == ["srv", "a b; rm -rf /", "$HOME"]
    assert_all_gone(tmp_path / "pids")


def test_conn_7_the_programs_stderr_is_kept_apart_from_its_lines(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[str], str]:
        session = await open_session("session_echo", tmp_path / "pids")
        await session.send("hi")
        seen = await take(session, 1)
        return seen, (await session.stop()).stderr

    seen, stderr = asyncio.run(scenario())
    assert seen == ["echo:hi"]
    assert stderr == "warming up"


@pytest.mark.parametrize("scenario", ["session_refuse", "not_ok", "no_ready"])
def test_conn_7_a_sandbox_that_cannot_start_fails_closed_and_leaves_nothing_running(
    scenario: str, tmp_path: Path
) -> None:
    with pytest.raises(RunnerError) as caught:
        asyncio.run(open_session(scenario, tmp_path / "pids"))
    assert str(caught.value)
    assert pids(tmp_path / "pids", "command") == []
    assert_all_gone(tmp_path / "pids")


def test_conn_7_a_missing_runner_program_fails_closed() -> None:
    missing = RunnerClient(["/nonexistent/node", "runner.mjs"], ENV)
    with pytest.raises(RunnerError, match="not found"):
        asyncio.run(missing.open_session(program(), on_domain=refuse))


def test_conn_7_the_exit_code_is_reported_after_the_last_line(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[str], int | None, str | None]:
        session = await open_session("session_lines_exit", tmp_path / "pids")
        seen = await collect(session)
        end = await session.wait()
        return seen, end.code, end.error

    assert asyncio.run(scenario()) == (["a", "b", "c"], 3, None)
    assert_all_gone(tmp_path / "pids")


def test_conn_7_a_slow_reader_still_gets_every_line_in_order(tmp_path: Path) -> None:
    async def scenario() -> list[str]:
        session = await open_session("session_many", tmp_path / "pids")
        await asyncio.sleep(0.5)  # far more lines than the session holds, read late
        return await collect(session)

    assert asyncio.run(scenario()) == [str(number) for number in range(1000)]


def test_conn_7_stop_lets_a_program_finish_within_the_grace_time(tmp_path: Path) -> None:
    async def scenario() -> tuple[float, int | None]:
        session = await open_session("session_echo", tmp_path / "pids")
        began = time.monotonic()
        end = await session.stop()
        return time.monotonic() - began, end.code

    took, code = asyncio.run(scenario())
    assert code == 0
    assert took < 1.5
    assert_all_gone(tmp_path / "pids")


def test_conn_7_a_program_that_ignores_stop_has_its_process_group_killed_after_the_grace_time(
    tmp_path: Path,
) -> None:
    async def scenario() -> tuple[float, int | None, list[str]]:
        session = await open_session("session_deaf", tmp_path / "pids", grace_secs=0.3)
        began = time.monotonic()
        end = await session.stop()
        return time.monotonic() - began, end.code, await collect(session)

    took, code, seen = asyncio.run(scenario())
    assert 0.3 <= took < 5
    assert code is None
    assert seen == []
    assert_all_gone(tmp_path / "pids")


def test_conn_10_a_line_over_the_limit_ends_the_session_with_an_error(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[str], str | None]:
        session = await open_session("session_oversize", tmp_path / "pids")
        seen = await collect(session)
        return seen, (await session.wait()).error

    seen, error = asyncio.run(scenario())
    assert seen == []
    assert error is not None
    assert "limit" in error
    assert_all_gone(tmp_path / "pids")


@pytest.mark.parametrize("scenario", ["session_stray", "session_crash"])
def test_conn_7_a_runner_that_misbehaves_or_dies_ends_the_session_with_an_error(
    scenario: str, tmp_path: Path
) -> None:
    async def scenario_run() -> tuple[list[str], str | None, str]:
        session = await open_session(scenario, tmp_path / "pids")
        seen = await collect(session)
        end = await session.wait()
        return seen, end.error, end.stderr

    seen, error, _ = asyncio.run(scenario_run())
    assert seen == []
    assert error
    assert_all_gone(tmp_path / "pids")


def test_conn_7_a_host_the_program_asks_for_is_put_to_the_user_and_a_no_is_reported(
    tmp_path: Path,
) -> None:
    async def scenario() -> tuple[list[str], tuple[str, ...]]:
        session = await open_session("session_ask", tmp_path / "pids")
        seen = await collect(session)
        return seen, (await session.wait()).blocked

    assert asyncio.run(scenario()) == (["answer=False"], ("blocked.example:443",))


@pytest.mark.parametrize("line", ["", "two\nlines", "nul\0", "x" * (1024 * 1024 + 1)])
def test_conn_7_a_line_that_cannot_be_one_message_is_refused_and_the_session_goes_on(
    line: str, tmp_path: Path
) -> None:
    async def scenario() -> list[str]:
        session = await open_session("session_echo", tmp_path / "pids")
        with pytest.raises(RunnerError):
            await session.send(line)
        await session.send("still here")
        seen = await take(session, 1)
        await session.stop()
        return seen

    assert asyncio.run(scenario()) == ["echo:still here"]


def test_conn_7_nothing_can_be_sent_once_the_session_has_ended(tmp_path: Path) -> None:
    async def scenario() -> None:
        session = await open_session("session_lines_exit", tmp_path / "pids")
        await collect(session)
        await session.wait()
        with pytest.raises(RunnerError):
            await session.send("too late")

    asyncio.run(scenario())


def test_conn_7_the_runner_gets_the_sandbox_rules_and_the_named_environment(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        session = await open_session("session_echo", tmp_path / "pids")
        await session.stop()

    asyncio.run(scenario())
    sent = next(
        json.loads(line.split(" ", 1)[1])
        for line in (tmp_path / "pids").read_text().splitlines()
        if line.startswith("request")
    )
    assert sent == {
        "v": 1,
        "type": "session",
        "id": "session-1",
        "cwd": "/nonexistent/cwd",
        "env": SCRATCH,
        "config": CONFIG,
    }


def test_conn_7_a_program_killed_by_a_signal_is_reported_with_the_sandbox_violations(
    tmp_path: Path,
) -> None:
    async def scenario() -> tuple[str | None, int | None, tuple[str, ...]]:
        session = await open_session("session_killed", tmp_path / "pids")
        await collect(session)
        end = await session.wait()
        return end.signal, end.code, end.violations

    assert asyncio.run(scenario()) == ("SIGKILL", None, ("deny file-write-create /etc/x",))


def test_conn_10_a_line_of_exactly_the_limit_is_accepted_both_ways(tmp_path: Path) -> None:
    exact = "x" * (1024 * 1024)

    async def scenario() -> tuple[list[str], str | None]:
        session = await open_session("session_exact", tmp_path / "pids")
        seen = await collect(session)
        error = (await session.wait()).error
        sender = await open_session("session_echo", tmp_path / "pids2")
        await sender.send(exact)  # must not raise
        await sender.stop()
        return seen, error

    assert asyncio.run(scenario()) == ([exact], None)
