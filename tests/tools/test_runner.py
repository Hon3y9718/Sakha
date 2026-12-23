"""Acceptance tests for the runner client on a stand-in runner (docs/PLAN.md, SH 1-5, 7, 10)."""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest

from agentos.core.jsonvalue import JsonObject
from agentos.tools.runner import Ready, RunnerClient, RunnerError, RunReport, RunRequest

FAKE = str(Path(__file__).resolve().parents[1] / "support" / "fake_runner.py")
ENV = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "en_US.UTF-8"}
CONFIG: JsonObject = {
    "filesystem": {"denyRead": [], "allowRead": [], "allowWrite": [], "denyWrite": []},
    "network": {"allowedDomains": []},
}


def client(scenario: str, pidfile: Path | None = None) -> RunnerClient:
    command = [sys.executable, FAKE, scenario, *([str(pidfile)] if pidfile else [])]
    return RunnerClient(command, ENV)


def request(command: str = "true", scratch: str = "/nonexistent/scratch") -> RunRequest:
    env = {"PATH": "/usr/bin", "HOME": f"{scratch}/home", "TMPDIR": f"{scratch}/tmp"}
    return RunRequest("run-1", command, "/nonexistent/cwd", env, CONFIG)


async def refuse(host: str, port: int | None) -> bool:
    return False


async def allow(host: str, port: int | None) -> bool:
    return True


def run(
    scenario: str, *, pidfile: Path | None = None, timeout: float = 20.0, limit: int = 1024 * 1024
) -> RunReport:
    return asyncio.run(
        client(scenario, pidfile).run(
            request(), timeout=timeout, on_domain=refuse, capture_limit=limit
        )
    )


def pids(pidfile: Path, what: str) -> list[int]:
    return [
        int(line.split()[1]) for line in pidfile.read_text().splitlines() if line.startswith(what)
    ]


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def assert_all_gone(pidfile: Path) -> None:
    deadline = time.monotonic() + 5
    leftover = [p for what in ("runner", "command") for p in pids(pidfile, what) if alive(p)]
    while leftover and time.monotonic() < deadline:
        time.sleep(0.05)
        leftover = [p for p in leftover if alive(p)]
    assert leftover == []


# SH 1: the startup check


def test_sh_1_the_check_accepts_the_pinned_srt_and_returns_what_the_runner_said() -> None:
    ready = asyncio.run(client("check_ok").check())
    assert isinstance(ready, Ready)
    assert (ready.srt_version, ready.ok) == ("0.0.84", True)


@pytest.mark.parametrize(
    ("scenario", "reason"),
    [
        ("check_old", "0.0.83"),
        ("check_bad", "bwrap is missing"),
        ("check_silent", "boom"),
        ("check_garbage", "not understood"),
    ],
)
def test_sh_1_the_check_names_the_reason_when_the_runner_cannot_be_used(
    scenario: str, reason: str
) -> None:
    with pytest.raises(RunnerError, match=reason):
        asyncio.run(client(scenario).check())


def test_sh_1_a_missing_node_is_reported_at_startup() -> None:
    missing = RunnerClient(["/no/such/node", "runner.mjs"], ENV)
    with pytest.raises(RunnerError, match="not found"):
        asyncio.run(missing.check())
    with pytest.raises(RunnerError, match="not found"):
        asyncio.run(missing.run(request(), timeout=5, on_domain=refuse))


# A run that works


def test_sh_run_reports_the_output_and_exit_code_the_runner_gave() -> None:
    report = run("exit3")
    assert (report.code, report.signal) == (3, None)
    assert (report.stdout, report.stderr) == ("out\n", "err\n")
    assert (report.timed_out, report.dropped, report.violations, report.blocked) == (
        False,
        0,
        (),
        (),
    )


def test_sh_run_reports_a_signal_when_that_is_how_the_command_ended() -> None:
    report = run("signal")
    assert (report.code, report.signal) == (None, "SIGSEGV")


# SH 3: what is sent to the runner, and what it runs under


def test_sh_3_the_run_message_has_exactly_the_request_and_nothing_else() -> None:
    sent = json.loads(run("echo_run").stdout)
    assert sent == {
        "v": 1,
        "type": "run",
        "id": "run-1",
        "command": "true",
        "cwd": "/nonexistent/cwd",
        "env": request().env,
        "config": CONFIG,
    }


def test_sh_3_the_runner_itself_starts_with_only_the_scrubbed_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-should-never-reach-the-runner")
    seen = run("echo_env").stdout.split()
    assert set(seen) <= {"PATH", "HOME", "LANG", "LC_CTYPE", "__CF_USER_TEXT_ENCODING"}
    assert {"PATH", "HOME", "LANG"} <= set(seen)
    assert "ANTHROPIC_API_KEY" not in seen


# SH 7 and SH 6/18: reports and questions from the runner


def test_sh_7_violations_come_back_with_the_report() -> None:
    report = run("violation")
    assert report.code == 1
    assert report.violations == (
        "deny file-write-create /outside/y.txt",
        "deny file-read-data /Users/x/.ssh",
    )


@pytest.mark.parametrize(
    ("answerer", "said", "blocked"), [(refuse, "False", True), (allow, "True", False)]
)
def test_sh_18_a_domain_question_is_answered_by_the_callback_and_a_refusal_is_recorded(
    answerer: object, said: str, blocked: bool
) -> None:
    report = asyncio.run(
        client("ask").run(request(), timeout=20, on_domain=answerer)  # type: ignore[arg-type]
    )
    assert report.stdout == f"answer={said} id=q1"
    assert report.blocked == (("blocked.example:443",) if blocked else ())


# SH 5: capture limit


def test_sh_5_output_past_the_capture_limit_is_dropped_and_counted_per_stream() -> None:
    report = run("big", limit=1000)
    assert len(report.stdout.encode()) == 1000
    assert report.stderr == "small error\n"
    assert report.dropped == 48 * 65536 - 1000


# SH 10: a runner that breaks the protocol


@pytest.mark.parametrize(
    "scenario",
    [
        "crash",
        "garbage",
        "wrong_version",
        "unknown_type",
        "extra_field",
        "bad_pid",
        "oversize",
        "no_exit",
        "error",
        "second_ready",
    ],
)
def test_sh_10_a_runner_that_breaks_the_protocol_fails_the_run_and_is_killed(
    scenario: str, tmp_path: Path
) -> None:
    pidfile = tmp_path / "pids"
    with pytest.raises(RunnerError):
        run(scenario, pidfile=pidfile)
    assert_all_gone(pidfile)


def test_sh_10_what_the_runner_says_about_an_error_is_shown_without_control_characters() -> None:
    with pytest.raises(RunnerError) as caught:
        run("error")
    text = str(caught.value)
    assert "bad" in text
    assert "thing" in text
    assert not any(ord(char) < 32 or ord(char) == 127 for char in text)


def test_sh_10_a_noisy_runner_stderr_never_blocks_the_run() -> None:
    assert run("noisy_stderr").stdout == "done\n"


# SH 4: timeout, SH 10: cancel, and leftovers


def test_sh_4_a_run_past_its_timeout_is_killed_with_the_commands_whole_group(
    tmp_path: Path,
) -> None:
    pidfile = tmp_path / "pids"
    started = time.monotonic()
    report = run("hang", pidfile=pidfile, timeout=0.5)
    assert time.monotonic() - started < 10
    assert report.timed_out is True
    assert (report.code, report.signal) == (None, None)
    assert report.stdout == "before the hang\n"
    assert_all_gone(pidfile)


def test_sh_10_cancelling_a_run_kills_the_runner_and_the_command(tmp_path: Path) -> None:
    pidfile = tmp_path / "pids"

    async def scenario() -> None:
        task = asyncio.create_task(
            client("hang", pidfile).run(request(), timeout=60, on_domain=refuse)
        )
        while not pidfile.exists() or not pids(pidfile, "command"):
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert_all_gone(pidfile)


def test_sh_10_a_process_the_command_left_behind_is_killed_when_the_run_ends(
    tmp_path: Path,
) -> None:
    pidfile = tmp_path / "pids"
    report = run("leftover", pidfile=pidfile)
    assert report.code == 0
    assert_all_gone(pidfile)


# More of SH 1, 5, 7, 10 and 18: the exact edges


def test_sh_10_the_runner_gets_its_own_process_group_so_it_can_be_killed_whole(
    tmp_path: Path,
) -> None:
    pidfile = tmp_path / "pids"
    run("ok", pidfile=pidfile)
    assert "leader True" in pidfile.read_text()


def test_sh_10_without_stderr_text_the_failure_message_is_just_the_failure(tmp_path: Path) -> None:
    with pytest.raises(RunnerError) as caught:
        run("crash")
    assert str(caught.value) == "the runner ended without finishing"


@pytest.mark.parametrize("scenario", ["no_ready", "not_ok"])
def test_sh_10_a_runner_that_does_not_start_with_a_good_ready_fails_the_run(scenario: str) -> None:
    with pytest.raises(RunnerError, match="ready"):
        run(scenario)


def test_sh_10_what_the_runner_says_in_an_error_is_cut_to_a_short_length() -> None:
    with pytest.raises(RunnerError) as caught:
        run("error_long")
    assert "m" * 300 in str(caught.value)
    assert "m" * 301 not in str(caught.value)


def test_sh_1_a_wrong_version_is_named_but_a_huge_one_is_cut_short() -> None:
    with pytest.raises(RunnerError) as caught:
        asyncio.run(client("check_long").check())
    assert "9" * 40 in str(caught.value)
    assert "9" * 41 not in str(caught.value)
    assert len(str(caught.value)) < 150


def test_sh_7_a_violation_line_is_cut_to_500_characters() -> None:
    assert [len(line) for line in run("violation_long").violations] == [500]


def test_sh_5_output_cut_in_the_middle_of_a_character_keeps_only_whole_characters() -> None:
    assert run("accents", limit=5).stdout == "éé"


def test_sh_18_the_callback_is_given_the_host_and_port_and_a_missing_port_stays_missing() -> None:
    asked: list[tuple[str, int | None]] = []

    async def record(host: str, port: int | None) -> bool:
        asked.append((host, port))
        return False

    report = asyncio.run(client("ask").run(request(), timeout=20, on_domain=record))
    assert asked == [("blocked.example", 443)]
    assert report.blocked == ("blocked.example:443",)
    report = asyncio.run(client("ask_noport").run(request(), timeout=20, on_domain=record))
    assert report.blocked == ("blocked.example",)


def test_sh_10_a_runner_that_reported_the_end_gets_time_to_tidy_up_before_it_is_stopped(
    tmp_path: Path,
) -> None:
    pidfile = tmp_path / "pids"
    run("tidy", pidfile=pidfile)
    assert "tidied 1" in pidfile.read_text()


def test_sh_10_a_runner_that_reports_the_end_but_never_exits_is_stopped_after_the_grace_period(
    tmp_path: Path,
) -> None:
    pidfile = tmp_path / "pids"
    command = [sys.executable, FAKE, "exit_then_hang", str(pidfile)]
    started = time.monotonic()
    report = asyncio.run(
        RunnerClient(command, ENV, grace_secs=0.3).run(request(), timeout=20, on_domain=refuse)
    )
    assert report.code == 0
    assert time.monotonic() - started < 10
    assert_all_gone(pidfile)


def test_sh_10_a_command_whose_pid_never_arrived_is_still_killed_when_the_run_ends(
    tmp_path: Path,
) -> None:
    pidfile = tmp_path / "pids"
    report = run("unknown_pid", pidfile=pidfile, timeout=0.5)
    assert report.timed_out is True
    assert_all_gone(pidfile)


def test_sh_7_no_more_than_fifty_violations_are_kept() -> None:
    violations = run("violation_many").violations
    assert len(violations) == 50
    assert violations[0] == "deny number 0"
    assert violations[-1] == "deny number 49"


# NET 6: the command's own clock stands still while the user decides


def slow(seconds: float, answer: bool = True):  # type: ignore[no-untyped-def]
    async def answerer(host: str, port: int | None) -> bool:
        await asyncio.sleep(seconds)
        return answer

    return answerer


def test_net_6_waiting_for_the_user_longer_than_the_time_limit_does_not_time_the_command_out() -> (
    None
):
    started = time.monotonic()
    report = asyncio.run(client("ask").run(request(), timeout=0.5, on_domain=slow(1.5)))
    assert time.monotonic() - started >= 1.4
    assert not report.timed_out
    assert report.stdout == "answer=True id=q1"


def test_net_6_the_command_still_gets_only_its_own_time_after_the_answer_comes() -> None:
    started = time.monotonic()
    report = asyncio.run(client("ask_hang").run(request(), timeout=0.6, on_domain=slow(1.0)))
    took = time.monotonic() - started
    assert report.stdout == "answer=True id=q1"  # the answer arrived after the limit had passed
    assert report.timed_out
    assert 1.5 <= took < 6.0  # the 1.0 s of waiting, then the command's own 0.6 s


def test_net_6_an_answer_that_fails_still_gives_the_clock_back_and_the_error_goes_on() -> None:
    async def broken(host: str, port: int | None) -> bool:
        await asyncio.sleep(0.2)
        raise RuntimeError("the question could not be asked")

    with pytest.raises(RuntimeError):
        asyncio.run(client("ask").run(request(), timeout=5, on_domain=broken))
