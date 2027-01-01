"""Acceptance tests for the plain commands (docs/PLAN.md, STA 1, 3, 4, 5, 9 to 14)."""

import asyncio
import logging
import os
import signal
import sqlite3
import stat
import subprocess
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path

import pytest

from agentos.cli.commands import USAGE
from agentos.cli.home import prepare_home
from agentos.cli.usage import CLI_COMMANDS, command_usage
from agentos.core.config import parse_config
from agentos.core.ids import TaskId
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import DEFAULT_MODEL
from agentos.core.secrets import Redactor
from agentos.models.http import HttpResponse
from agentos.store.logs import SqliteLogHandler
from tests.support.replies import InOrder, text_reply, tool_call_reply
from tests.support.terminal import (
    DEVELOPMENT,
    FAKE_RUNNER,
    FIXTURES,
    KEY,
    Terminal,
    configured,
)
from tests.support.transport import FixtureTransport

# STA 1: the arguments


@pytest.mark.parametrize(
    "argv",
    [
        ["bogus"],
        ["run"],
        ["run", "a", "b"],
        ["tasks", "--limit"],
        ["tasks", "--limit", "x"],
        ["tasks", "--limit", "0"],
        ["tasks", "extra"],
        ["audit"],
        ["keys", "extra"],
        [""],
    ],
)
def test_sta_1_anything_else_prints_the_usage_to_standard_error_and_exits_2(
    argv: list[str], tmp_path: Path
) -> None:
    term = Terminal(tmp_path)
    assert term.run(*argv) == 2
    if argv[0] in {c.name for c in CLI_COMMANDS}:
        assert command_usage(argv[0]) in term.err
        assert USAGE not in "\n".join(term.err)
    else:
        assert USAGE in term.err
    assert term.out == []
    assert not term.agentos.exists()  # a typo leaves nothing behind


@pytest.mark.parametrize("word", ["help", "--help", "-h"])
def test_sta_1_help_prints_the_usage_to_standard_output(word: str, tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run(word) == 0
    assert term.out == [USAGE]


def test_sta_1_with_no_arguments_and_no_terminal_the_usage_is_shown(tmp_path: Path) -> None:
    term = Terminal(tmp_path, interactive=False)
    assert term.run() == 2
    assert USAGE in term.err


# STA 9: run


def test_sta_9_run_prints_the_reply_to_standard_output_and_the_task_id_to_standard_error(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    assert term.run("run", "say hello") == 0
    assert term.out == ["Hello!"]
    (line,) = [line for line in term.err if line.startswith("task ")]
    assert len(line) > len("task ")
    assert stat.S_IMODE((term.agentos / "agentos.db").stat().st_mode) == 0o600


def test_sta_9_run_dash_reads_the_request_from_standard_input(tmp_path: Path) -> None:
    term = configured(tmp_path)
    term.stdin = "from stdin\n"
    assert term.run("run", "-") == 0
    assert "from stdin" in str(term.transport.sent[0].body)


def test_sta_9_an_empty_request_exits_2_and_runs_nothing(tmp_path: Path) -> None:
    term = configured(tmp_path)
    term.stdin = "  \n"
    assert term.run("run", "-") == 2
    assert term.transport.sent == []


def test_sta_9_a_failed_task_exits_1_with_the_reason_on_standard_error(tmp_path: Path) -> None:
    term = configured(tmp_path)
    term.transport = FixtureTransport(status=500, reply="{}")
    assert term.run("run", "hi") == 1
    assert term.out == []
    assert any("failed" in line for line in term.err)


def test_sta_9_ctrl_c_during_a_run_cancels_the_task_and_exits_130(tmp_path: Path) -> None:
    class Interrupting(FixtureTransport):
        async def post_json(
            self, url: str, headers: Mapping[str, str], body: JsonObject
        ) -> HttpResponse:
            signal.raise_signal(signal.SIGINT)
            await asyncio.sleep(30)
            raise AssertionError("not reached")

    term = configured(tmp_path)
    term.transport = Interrupting()
    before = signal.signal(signal.SIGINT, signal.default_int_handler)  # asyncio.run needs this one
    try:
        assert term.run("run", "hi") == 130
    finally:
        signal.signal(signal.SIGINT, before)
    assert term.run("tasks") == 0
    assert any("cancelled" in line for line in term.out)


def test_sta_9_something_that_needs_approval_is_denied_with_no_approver_and_nothing_is_deleted(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    victim = tmp_path / "work" / "x.txt"
    victim.write_text("keep me")
    term.transport = InOrder(
        tool_call_reply("delete_file", path="x.txt"), text_reply("It was not allowed.")
    )
    assert term.run("run", "delete x.txt") == 0
    assert term.out == ["It was not allowed."]
    assert victim.read_text() == "keep me"
    task_id = next(line[5:] for line in term.err if line.startswith("task "))
    term.out.clear()
    term.run("audit", task_id)
    asked = [line for line in term.out if "approval_answered" in line]
    assert len(asked) == 1
    assert "no_approver" in asked[0]


# STA 10, 11: tasks and audit


def test_sta_10_tasks_lists_what_ran_and_with_none_says_so(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert term.run("tasks") == 0
    assert term.out == ["no tasks yet"]
    term.run("run", "first thing")
    term.run("run", "second thing")
    term.out.clear()
    assert term.run("tasks") == 0
    assert [line.rsplit("  ", 1)[1] for line in term.out] == ["second thing", "first thing"]
    term.out.clear()
    assert term.run("tasks", "--limit", "1") == 0
    assert len(term.out) == 1


def test_sta_11_audit_shows_one_tasks_events_and_an_unknown_id_exits_1(tmp_path: Path) -> None:
    term = configured(tmp_path)
    term.run("run", "hello")
    task_id = next(line[5:] for line in term.err if line.startswith("task "))
    term.out.clear()
    assert term.run("audit", task_id) == 0
    assert "task_started" in term.out[0]
    assert "task_finished" in term.out[-1]
    for bad in (task_id[:-1] + ("0" if task_id[-1] != "0" else "1"), "nonsense"):
        term.err.clear()
        assert term.run("audit", bad) == 1
        assert term.err == ["no task with that id"]


def test_sta_11_tasks_and_audit_need_no_config_and_no_key(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("tasks") == 0
    assert term.out == ["no tasks yet"]
    assert not (term.agentos / "config.toml").exists()


# STA 3, 4: the config


def test_model_2_with_no_config_the_run_goes_on_with_the_default_and_writes_a_basic_config(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path)
    term.environ = {"OPENAI_API_KEY": KEY}
    assert term.run("run", "hi") == 0
    text = (term.agentos / "config.toml").read_text()
    assert parse_config(text).model == DEFAULT_MODEL
    assert KEY not in text
    grants = tomllib.loads(text)["grants"]["folder"]
    assert [grant["channel"] for grant in grants] == ["workspace"]


def test_model_3_with_no_config_no_key_and_no_terminal_it_exits_2_saying_to_run_agentos_keys(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path, interactive=False)
    assert term.run("run", "hi") == 2
    assert "agentos keys" in term.printed


def test_sta_4_an_invalid_config_exits_2_naming_the_problem_and_not_the_value(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path, 'model = "openai:m"\nmax_steps = "sk-secret-value"\n')
    assert term.run("run", "hi") == 2
    assert "max_steps" in term.printed
    assert "sk-secret-value" not in term.printed


# STA 5: the key


def test_sta_5_a_missing_key_with_no_terminal_exits_2_saying_to_run_agentos_keys(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    term.environ = {}
    term.interactive = False
    assert term.run("run", "hi") == 2
    assert "agentos keys" in term.printed
    assert "OPENAI_API_KEY" in term.printed


def test_sta_5_a_missing_key_on_a_terminal_is_asked_for_and_the_run_goes_on(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    term.environ = {}
    term.answers = ["y", KEY]
    assert term.run("run", "hi") == 0
    assert term.keychain.items  # saved for next time
    assert KEY not in term.printed


def test_sta_5_a_dim_line_says_where_the_key_came_from_and_never_shows_it(tmp_path: Path) -> None:
    term = configured(tmp_path)
    term.run("run", "hi")
    assert "using OPENAI_API_KEY from environment" in term.err
    assert KEY not in term.printed


# STA 12: keys


def test_sta_12_keys_runs_the_key_prompt_with_the_names_from_the_config(tmp_path: Path) -> None:
    term = configured(tmp_path, 'model = "openai:m"\n[secrets]\nopenai = "MY_OPENAI_KEY"\n')
    term.environ = {}
    term.answers = ["openai", KEY]
    assert term.run("keys") == 0
    assert ("agentos", "MY_OPENAI_KEY") in term.keychain.items


def test_sta_12_keys_works_with_no_config(tmp_path: Path) -> None:
    term = Terminal(tmp_path, "gemini", KEY)
    assert term.run("keys") == 0
    assert ("agentos", "GEMINI_API_KEY") in term.keychain.items


# STA 2: the home folder warnings


def test_sta_2_a_home_folder_other_users_can_read_gets_a_warning_and_the_run_goes_on(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    term.agentos.chmod(0o755)
    assert term.run("run", "hi") == 0
    assert any("other users" in line and "chmod 700" in line for line in term.err)


# STA 13, 14: what is printed


def test_sta_13_a_reply_with_escape_sequences_and_hiding_characters_is_shown_written_out(
    tmp_path: Path,
) -> None:
    reply = (
        (FIXTURES / "openai" / "reply_text.json")
        .read_text()
        .replace("Hello!", "line1\\nred\\u001b[31m x\\u202e")
    )
    term = configured(tmp_path)
    term.transport = FixtureTransport(reply=reply)
    assert term.run("run", "hi") == 0
    (text,) = term.out
    assert text == "line1\nred\\u{001B}[31m x\\u{202E}"


def test_sta_14_the_key_is_in_no_output_even_when_the_model_reply_repeats_it(
    tmp_path: Path,
) -> None:
    reply = (FIXTURES / "openai" / "reply_text.json").read_text().replace("Hello!", f"key {KEY}")
    term = configured(tmp_path)
    term.transport = FixtureTransport(reply=reply)
    term.run("run", "hi")
    term.run("audit", next(line[5:] for line in term.err if line.startswith("task ")))
    assert KEY not in term.printed


# STA 1: the real entry point


def run_agentos(tmp_path: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    code = "import sys; from agentos.cli import main; raise SystemExit(main())"
    return subprocess.run(
        [sys.executable, "-c", code, *argv],
        env={**os.environ, "AGENTOS_HOME": str(tmp_path / "home")},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_sta_1_the_installed_command_prints_help_and_lists_no_tasks_on_a_fresh_machine(
    tmp_path: Path,
) -> None:
    helped = run_agentos(tmp_path, "help")
    assert (helped.returncode, helped.stdout.strip()) == (0, USAGE)
    listed = run_agentos(tmp_path, "tasks")
    assert (listed.returncode, listed.stdout.strip()) == (0, "no tasks yet")
    assert stat.S_IMODE((tmp_path / "home").stat().st_mode) == 0o700
    bad = run_agentos(tmp_path, "bogus")
    assert (bad.returncode, bad.stdout) == (2, "")


# STA 5: a .env file counts only in development mode


def test_sta_5_in_development_mode_the_key_may_come_from_dot_env_in_the_current_folder(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path, DEVELOPMENT)
    term.environ = {}
    (tmp_path / ".env").write_text(f"OPENAI_API_KEY={KEY}\n")
    (tmp_path / ".env").chmod(0o600)
    assert term.run("run", "hi") == 0
    assert "using OPENAI_API_KEY from .env" in term.err


def test_sta_5_in_production_mode_dot_env_is_never_read(tmp_path: Path) -> None:
    term = configured(tmp_path)
    term.environ = {}
    term.interactive = False
    (tmp_path / ".env").write_text(f"OPENAI_API_KEY={KEY}\n")
    (tmp_path / ".env").chmod(0o600)
    assert term.run("run", "hi") == 2
    assert "using" not in term.printed


def test_sta_5_a_dot_env_other_users_can_read_is_warned_about(tmp_path: Path) -> None:
    term = configured(tmp_path, DEVELOPMENT)
    term.environ = {}
    (tmp_path / ".env").write_text(f"OPENAI_API_KEY={KEY}\n")
    (tmp_path / ".env").chmod(0o644)
    term.run("run", "hi")
    assert any(".env" in line and "other users" in line for line in term.err)
    assert KEY not in term.printed


# STA 12: keys exit codes


def test_sta_12_keys_exits_1_when_nothing_was_saved(tmp_path: Path) -> None:
    term = Terminal(tmp_path, interactive=False)
    assert term.run("keys") == 1
    assert term.keychain.items == {}


# STA 1, 10: limits and a damaged database


def test_sta_10_the_limit_may_be_one_to_a_thousand_and_no_more(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("tasks", "--limit", "1000") == 0
    assert term.run("tasks", "--limit", "1") == 0
    assert term.run("tasks", "--limit", "1001") == 2


def test_sta_8_a_damaged_database_exits_1_and_names_the_problem_not_a_crash(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path)
    term.agentos.mkdir(mode=0o700)
    (term.agentos / "agentos.db").write_bytes(b"this is not a database" * 100)
    (term.agentos / "agentos.db").chmod(0o600)
    assert term.run("tasks") == 1
    assert any("records" in line for line in term.err)


# STA 6: a shell that cannot start is said so once


def test_sta_6_a_shell_that_cannot_start_is_reported_on_standard_error_and_the_run_goes_on(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    term.runner = [sys.executable, FAKE_RUNNER, "check_old"]
    assert term.run("run", "hi") == 0
    assert sum(line.startswith("The shell tool is off") for line in term.err) == 1
    assert term.out == ["Hello!"]


def test_sta_5_a_provider_that_needs_no_key_runs_without_one(tmp_path: Path) -> None:
    term = configured(tmp_path, 'model = "ollama:llama3"\n')
    term.environ = {}
    term.interactive = False
    assert term.run("run", "hi") == 0
    assert not any(line.startswith("using") for line in term.err)


# LOG 6 and 7: reading the log


def fields_of(line: str) -> list[str]:
    return line.split()


def test_log_6_logs_lists_what_a_task_logged_oldest_first(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert term.run("run", "hi") == 0
    term.out.clear()
    assert term.run("logs") == 0
    assert [fields_of(line)[3] for line in term.out] == [
        "task",
        "agent_step",
        "model_call",
        "task",
    ]
    assert all(fields_of(line)[2] == "INFO" for line in term.out)


def test_log_6_task_level_and_limit_narrow_what_is_shown(tmp_path: Path) -> None:
    term = configured(tmp_path)
    term.run("run", "first")
    first = next(line[5:] for line in term.err if line.startswith("task "))
    term.run("run", "second")
    term.out.clear()
    assert term.run("logs", "--task", first) == 0
    assert len(term.out) == 4
    assert all(first in line for line in term.out)
    term.out.clear()
    assert term.run("logs", "--limit", "3") == 0
    assert len(term.out) == 3
    term.out.clear()
    assert term.run("logs", "--level", "WARNING") == 0
    assert term.out == ["no log records"]
    term.out.clear()
    assert term.run("logs", "--level", "debug", "--limit", "1", "--task", first) == 0
    assert len(term.out) == 1


def test_log_6_a_task_with_no_records_and_a_fresh_home_both_say_so(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("logs") == 0
    assert term.out == ["no log records"]
    term.out.clear()
    assert term.run("logs", "--task", str(TaskId.new())) == 0
    assert term.out == ["no log records"]


@pytest.mark.parametrize(
    "argv",
    [
        ["logs", "--level", "loud"],
        ["logs", "--task", "nonsense"],
        ["logs", "--limit", "0"],
        ["logs", "--limit", "1001"],
        ["logs", "--limit", "x"],
        ["logs", "--limit"],
        ["logs", "--bogus", "1"],
        ["logs", "extra"],
        ["logs", "--level", "info", "--level", "debug"],
    ],
)
def test_log_6_a_bad_option_is_a_usage_error_and_prints_nothing_else(
    argv: list[str], tmp_path: Path
) -> None:
    term = Terminal(tmp_path)
    assert term.run(*argv) == 2
    assert command_usage("logs") in term.err
    assert USAGE not in "\n".join(term.err)
    assert term.out == []


def test_log_6_what_is_printed_from_the_log_is_made_safe(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    prepare_home(term.agentos)
    handler = SqliteLogHandler(term.agentos / "agentos.db", Redactor([]))
    record = logging.getLogger("x").makeRecord(
        "x", logging.WARNING, "", 0, "bad\x1b[31m\ntext" + chr(0x202E), (), None
    )
    handler.handle(record)
    handler.close()
    assert term.run("logs") == 0
    (line,) = term.out
    assert "\x1b" not in line
    assert chr(0x202E) not in line
    assert "\\u{001B}" in line


def test_log_6_a_log_table_that_cannot_be_read_gives_an_error_and_exit_1(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    prepare_home(term.agentos)
    database = sqlite3.connect(term.agentos / "agentos.db")
    database.execute("CREATE TABLE logs (unrelated TEXT)")
    database.commit()
    database.close()
    assert term.run("logs") == 1
    assert any("log" in line for line in term.err)


def test_log_7_a_bad_log_level_in_the_environment_stops_a_run_and_names_the_variable(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path, AGENTOS_LOG="loud")
    assert term.run("run", "hi") == 2
    assert "AGENTOS_LOG" in term.printed
    assert term.transport.sent == []


def test_log_7_the_level_in_the_environment_decides_what_is_kept(tmp_path: Path) -> None:
    term = configured(tmp_path, AGENTOS_LOG="warning")
    assert term.run("run", "hi") == 0
    term.out.clear()
    assert term.run("logs") == 0
    assert term.out == ["no log records"]


def test_log_8_a_log_table_that_cannot_be_used_does_not_stop_a_run(tmp_path: Path) -> None:
    term = configured(tmp_path)
    database = sqlite3.connect(term.agentos / "agentos.db")
    database.execute("CREATE TABLE logs (unrelated TEXT)")
    database.commit()
    database.close()
    assert term.run("run", "hi") == 0
    assert term.out == ["Hello!"]
    assert any("not logged" in line for line in term.err)
