"""Acceptance tests for `agentos debug export` (docs/PLAN.md, DBG 1, 3-7)."""

import asyncio
import json
import logging
import os
import platform
import re
import stat
import tempfile
import time
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from uuid import uuid7

import pytest

from agentos.core.audit import Actor, AuditEvent
from agentos.core.config import ShellConfig
from agentos.core.devices import DeviceKind
from agentos.core.ids import TaskId, UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.secrets import Redactor
from agentos.core.task import Channel, Running, Sender, Succeeded, Task, UserCommand
from agentos.core.time import Timestamp
from agentos.store.audit import SqliteAuditLog
from agentos.store.logs import SqliteLogHandler
from agentos.store.tasks import SqliteTaskStore
from agentos.tools.folders import AllowedFolders
from agentos.tools.shell import start_shell
from tests.support.terminal import KEY, Terminal, configured

FILES = {
    "timeline.md",
    "events.jsonl",
    "config.redacted.toml",
    "environment.json",
    "README.txt",
}
SECRET_TEXT = "my private plan: buy a house"
DAY = 86_400_000
BASE = 1_766_000_000_000  # 2025-12-17, well before "now"


def seed(
    term: Terminal,
    text: str = SECRET_TEXT,
    *,
    at: int = BASE,
    sender: Sender | None = None,
    detail: JsonObject | None = None,
) -> TaskId:
    """One finished task with audit events and log rows, written through the real stores."""
    path = term.agentos / "agentos.db"
    task = Task(
        TaskId.new(),
        UserId.local(),
        UserCommand(Channel.API if sender else Channel.CLI, sender),
        text,
        Succeeded("done"),
        Timestamp(at),
        Timestamp(at + 3000),
    )
    tasks = SqliteTaskStore(path, Redactor([]))
    audit = SqliteAuditLog(path, Redactor([]))
    logs = SqliteLogHandler(path, Redactor([]))
    try:
        tasks.insert(Task(task.id, task.user, task.origin, text, Running(), task.created_at, None))
        tasks.finish(task)
        events: list[tuple[str, JsonObject]] = [
            ("task_started", {"input": text}),
            ("model_call", {"model": "m1", "tokens_in": 5, "tokens_out": 2, "latency_ms": 9}),
            ("tool_returned", {"tool": "read_file", "output": text, **(detail or {})}),
            ("task_finished", {"status": "succeeded", "reply": text}),
        ]
        for n, (kind, body) in enumerate(events):
            audit.append(
                AuditEvent(
                    uuid7(),
                    Timestamp(at + n * 100),
                    UserId.local(),
                    task.id,
                    Actor("agent", "main"),
                    kind,
                    "ok",
                    body,
                )
            )
        record = logging.LogRecord("agentos.model", logging.INFO, "", 0, "model call", None, None)
        record.created = (at + 50) / 1000
        record.task_id = str(task.id)
        record.event = "model_call"
        record.step = 2
        record.data = {"tokens_in": 5, "cost": 0.25, "stop_reason": "end_turn", **(detail or {})}
        logs.emit(record)
    finally:
        tasks.close()
        audit.close()
        logs.close()
    return task.id


CONFIG_WITH_CONNECTORS = (
    'model = "openai:gpt-test"\n[files]\nallowed = ["~/work", "~/notes"]\n'
    "[connectors.gmail]\nenabled = true\n[connectors.calendar]\nenabled = true\n"
)


def export(term: Terminal, *argv: str) -> int:
    return term.run("debug", "export", *argv)


def read_zip(path: Path) -> dict[str, str]:
    with zipfile.ZipFile(path) as zf:
        return {name: zf.read(name).decode() for name in zf.namelist()}


def written(term: Terminal) -> list[Path]:
    return sorted(term.home.glob("*.zip"))


def audit_events(term: Terminal) -> list[AuditEvent]:
    log = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    try:
        return log.without_task()
    finally:
        log.close()


# DBG 1


def test_dbg_1_a_task_export_writes_one_zip_with_the_five_files(tmp_path: Path) -> None:
    term = configured(tmp_path)
    task = seed(term)
    assert export(term, "--task", str(task), "--out", "out.zip") == 0
    files = read_zip(tmp_path / "out.zip")
    assert set(files) == FILES
    assert str(task) in files["timeline.md"]
    assert str(task) in files["events.jsonl"]
    assert all(files[name].strip() for name in FILES)


def test_dbg_1_the_timeline_carries_cost_and_stop_reason_from_the_log(tmp_path: Path) -> None:
    term = configured(tmp_path)
    task = seed(term)
    export(term, "--task", str(task), "--out", "out.zip")
    timeline = read_zip(tmp_path / "out.zip")["timeline.md"]
    assert "cost 0.25" in timeline
    assert "stopped: end_turn" in timeline


def test_dbg_1_no_matching_task_says_so_and_writes_nothing(tmp_path: Path) -> None:
    term = configured(tmp_path)
    seed(term)
    before = (term.agentos / "agentos.db").read_bytes()
    assert export(term, "--task", str(TaskId.new()), "--out", "out.zip") == 1
    assert export(term, "--task", "nonsense") == 1
    assert term.err.count("no matching task") == 2
    assert written(term) == []
    assert not (tmp_path / "out.zip").exists()
    assert (term.agentos / "agentos.db").read_bytes() == before


def test_dbg_1_with_no_tasks_at_all_nothing_is_written_and_no_home_is_made(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert export(term) == 1
    assert "no matching task" in term.err
    assert written(term) == []


def test_dbg_1_with_no_selector_the_last_task_is_exported(tmp_path: Path) -> None:
    term = configured(tmp_path)
    old, new = seed(term, "first one", at=BASE), seed(term, "second one", at=BASE + DAY)
    assert export(term, "--out", "last.zip") == 0
    timeline = read_zip(tmp_path / "last.zip")["timeline.md"]
    assert str(new) in timeline
    assert str(old) not in timeline


def test_dbg_1_last_n_exports_the_newest_n_tasks(tmp_path: Path) -> None:
    term = configured(tmp_path)
    ids = [seed(term, at=BASE + n * DAY) for n in range(3)]
    assert export(term, "--last", "2", "--out", "out.zip") == 0
    timeline = read_zip(tmp_path / "out.zip")["timeline.md"]
    assert [str(i) in timeline for i in ids] == [False, True, True]


def test_dbg_1_device_exports_only_tasks_that_device_sent(tmp_path: Path) -> None:
    term = configured(tmp_path)
    phone = seed(term, sender=Sender("phone", DeviceKind.DEVICE))
    other = seed(term, sender=Sender("laptop", DeviceKind.DEVICE))
    assert export(term, "--device", "phone", "--out", "out.zip") == 0
    timeline = read_zip(tmp_path / "out.zip")["timeline.md"]
    assert str(phone) in timeline
    assert str(other) not in timeline
    assert export(term, "--device", "tablet", "--out", "none.zip") == 1
    assert not (tmp_path / "none.zip").exists()


def test_dbg_1_since_exports_only_tasks_from_that_time_on(tmp_path: Path) -> None:
    term = configured(tmp_path)
    old, new = seed(term, at=BASE), seed(term, at=BASE + 10 * DAY)
    assert export(term, "--since", "2025-12-20", "--out", "out.zip") == 0
    timeline = read_zip(tmp_path / "out.zip")["timeline.md"]
    assert str(new) in timeline
    assert str(old) not in timeline


def test_dbg_1_since_also_takes_how_long_ago(tmp_path: Path) -> None:
    term = configured(tmp_path)
    seed(term, at=BASE)
    assert export(term, "--since", "1d", "--out", "none.zip") == 1
    assert export(term, "--since", "5000d", "--out", "all.zip") == 0


@pytest.mark.parametrize(
    "argv",
    [
        ["--task", "x", "--last", "2"],
        ["--last", "1", "--device", "phone"],
        ["--device", "phone", "--since", "1d"],
        ["--last", "0"],
        ["--last", "many"],
        ["--last", "1001"],
        ["--full", "--full"],
        ["--since", "yesterday"],
        ["--device", ""],
        ["--out"],
        ["--last", "1", "--last", "2"],
        ["--bogus"],
    ],
)
def test_dbg_1_exactly_one_selector_applies_and_bad_options_are_refused(
    tmp_path: Path, argv: list[str]
) -> None:
    term = configured(tmp_path)
    seed(term)
    assert export(term, *argv) == 2
    assert "usage:" in term.printed
    assert "debug export" in term.printed
    assert written(term) == []


# DBG 3


def test_dbg_3_the_summary_is_the_default_and_holds_no_text(tmp_path: Path) -> None:
    term = configured(tmp_path)
    seed(term)
    assert export(term, "--out", "out.zip") == 0
    files = read_zip(tmp_path / "out.zip")
    assert "Level: summary" in files["timeline.md"]
    assert all(SECRET_TEXT not in text for text in files.values())


def test_dbg_3_full_includes_the_text_only_after_a_yes_to_the_warning(tmp_path: Path) -> None:
    term = configured(tmp_path)
    seed(term)
    term.answers = ["yes"]
    assert export(term, "--full", "--out", "out.zip") == 0
    assert SECRET_TEXT in read_zip(tmp_path / "out.zip")["events.jsonl"]
    assert "private" in term.printed


@pytest.mark.parametrize("answer", ["", "no", "y", "yes please"])
def test_dbg_3_full_without_a_clear_yes_writes_nothing(tmp_path: Path, answer: str) -> None:
    term = configured(tmp_path)
    seed(term)
    term.answers = [answer]
    assert export(term, "--full", "--out", "out.zip") == 1
    assert written(term) == []
    assert not (tmp_path / "out.zip").exists()
    assert audit_events(term) == []


def test_dbg_3_full_with_no_terminal_is_refused_and_says_why(tmp_path: Path) -> None:
    term = configured(tmp_path)
    term.interactive = False
    seed(term)
    assert export(term, "--full", "--out", "out.zip") == 2
    assert "terminal" in term.printed
    assert not (tmp_path / "out.zip").exists()
    assert audit_events(term) == []


def test_dbg_3_the_summary_works_with_no_terminal(tmp_path: Path) -> None:
    term = configured(tmp_path)
    term.interactive = False
    seed(term)
    assert export(term, "--out", "out.zip") == 0


# DBG 4

STAND_INS = {
    "OPENAI_API_KEY": KEY,
    "GOOGLE_CLIENT_SECRET": "gcs-4f8a9b1c2d3e5f607182",
    "GITHUB_TOKEN": "ghp_0123456789abcdefghij",
    "SESSION_COOKIE": "sid=7f3a9c1e5b2d4a6c8e0f",
}


def echo_secrets(term: Terminal, task: TaskId) -> None:
    """Replies, tool output and log lines that echo each stand-in, written without redaction."""
    path = term.agentos / "agentos.db"
    audit = SqliteAuditLog(path, Redactor([]))
    logs = SqliteLogHandler(path, Redactor([]))
    try:
        for n, secret in enumerate(STAND_INS.values()):
            audit.append(
                AuditEvent(
                    uuid7(),
                    Timestamp(BASE + 500 + n),
                    UserId.local(),
                    task,
                    Actor("agent", f"main-{secret}"),
                    f"echo_{n}",
                    "ok",
                    {"output": f"value {secret} end", "tool": secret, f"k{secret}": [secret]},
                )
            )
            record = logging.LogRecord(
                "agentos", logging.ERROR, "", 0, f"fail {secret}", None, None
            )
            record.created = (BASE + 600 + n) / 1000
            record.task_id = str(task)
            record.event = "tool_returned"
            record.data = {"result": "error", "error": secret, "detail": [secret]}
            logs.emit(record)
    finally:
        audit.close()
        logs.close()


@pytest.mark.parametrize("level", ["summary", "full"])
def test_dbg_4_no_secret_is_in_any_file_of_the_zip_at_either_level(
    tmp_path: Path, level: str
) -> None:
    config = (
        'model = "openai:gpt-test"\n[files]\nallowed = ["~/work"]\n'
        '[secrets]\nopenai = "OPENAI_API_KEY"\n'
        f'[extra]\napi_token = "{STAND_INS["GITHUB_TOKEN"]}"\n'
    )
    term = configured(tmp_path, config, **STAND_INS)
    echo_secrets(term, seed(term))
    term.answers = ["yes"]
    argv = ["--full"] if level == "full" else []
    assert export(term, *argv, "--out", "out.zip") == 0
    files = read_zip(tmp_path / "out.zip")
    assert set(files) == FILES
    for name, text in files.items():
        for secret in STAND_INS.values():
            assert secret not in text, (name, secret)
            assert secret not in json.dumps(text), (name, secret)
    assert "[REDACTED]" in files["events.jsonl"]
    assert all(secret not in term.printed for secret in STAND_INS.values())


def test_dbg_4_a_key_held_only_in_the_keychain_is_also_removed(tmp_path: Path) -> None:
    term = configured(tmp_path)
    del term.environ["OPENAI_API_KEY"]
    term.keychain.set_password("agentos", "OPENAI_API_KEY", KEY)
    task = seed(term)
    audit = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    audit.append(
        AuditEvent(
            uuid7(), Timestamp(BASE + 1), UserId.local(), task, Actor("agent", "a"), "note", "ok",
            {"tool": KEY},
        )
    )  # fmt: skip
    audit.close()
    assert export(term, "--out", "out.zip") == 0
    assert all(KEY not in text for text in read_zip(tmp_path / "out.zip").values())


def test_dbg_4_environment_json_names_what_is_on_and_holds_no_environment_values(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path, HOME_VALUE="/home/someone-private", **STAND_INS)
    seed(term)
    assert export(term, "--out", "out.zip") == 0
    text = read_zip(tmp_path / "out.zip")["environment.json"]
    data = json.loads(text)
    assert {"agentos_version", "python_version", "platform", "connectors", "folders"} <= set(data)
    assert data["folders"] == ["~/work"]
    for value in [*STAND_INS.values(), "/home/someone-private"]:
        assert value not in text


# DBG 5


def test_dbg_5_export_changes_neither_the_config_nor_the_records_it_read(tmp_path: Path) -> None:
    term = configured(tmp_path)
    seed(term)
    config = (term.agentos / "config.toml").read_bytes()
    before = audit_events(term)
    assert export(term, "--out", "out.zip") == 0
    assert (term.agentos / "config.toml").read_bytes() == config
    after = audit_events(term)
    assert after[: len(before)] == before
    assert [e.kind for e in after[len(before) :]] == ["debug_exported"]
    tasks = SqliteTaskStore(term.agentos / "agentos.db", Redactor([]))
    try:
        assert len(tasks.recent(UserId.local(), 10)) == 1
    finally:
        tasks.close()


def test_dbg_5_export_makes_no_network_call(tmp_path: Path) -> None:
    term = configured(tmp_path)
    seed(term)
    assert export(term, "--out", "out.zip") == 0
    assert term.transport.sent == []  # type: ignore[attr-defined]


def test_dbg_5_the_zip_is_readable_only_by_its_owner(tmp_path: Path) -> None:
    term = configured(tmp_path)
    seed(term)
    old = os.umask(0)
    try:
        assert export(term, "--out", "out.zip") == 0
    finally:
        os.umask(old)
    assert stat.S_IMODE((tmp_path / "out.zip").stat().st_mode) == 0o600


def test_dbg_5_an_existing_file_is_never_overwritten(tmp_path: Path) -> None:
    term = configured(tmp_path)
    seed(term)
    (tmp_path / "out.zip").write_text("precious")
    assert export(term, "--out", "out.zip") == 1
    assert (tmp_path / "out.zip").read_text() == "precious"
    assert "already exists" in term.printed
    assert audit_events(term) == []


def test_dbg_5_a_link_in_the_way_is_not_followed(tmp_path: Path) -> None:
    term = configured(tmp_path)
    seed(term)
    (tmp_path / "target").write_text("precious")
    (tmp_path / "out.zip").symlink_to(tmp_path / "target")
    assert export(term, "--out", "out.zip") == 1
    assert (tmp_path / "target").read_text() == "precious"


def test_dbg_5_the_default_name_carries_the_time_and_lands_in_the_current_folder(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    seed(term)
    assert export(term) == 0
    (zip_path,) = written(term)
    assert re.fullmatch(r"agentos-debug-\d{8}-\d{6}\.zip", zip_path.name)
    assert zip_path.name in " ".join(term.out)


def test_dbg_5_a_missing_folder_for_the_file_is_reported_and_nothing_is_left(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    seed(term)
    assert export(term, "--out", "nowhere/out.zip") == 1
    assert "cannot write" in term.printed
    assert audit_events(term) == []


# DBG 7


def test_dbg_7_every_export_is_audited_with_ids_level_and_file_name_and_no_content(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    first, second = seed(term, at=BASE), seed(term, at=BASE + DAY)
    assert export(term, "--last", "2", "--out", "out.zip") == 0
    term.answers = ["yes"]
    assert export(term, "--task", str(second), "--full", "--out", "two.zip") == 0
    one, two = audit_events(term)
    assert (one.kind, one.outcome, one.actor.kind) == ("debug_exported", "ok", "user")
    assert one.detail == {"tasks": [str(first), str(second)], "level": "summary", "file": "out.zip"}
    assert two.detail == {"tasks": [str(second)], "level": "full", "file": "two.zip"}
    assert SECRET_TEXT not in repr([one, two])


# DBG 6: the built-in agent's shell cannot read the AgentOS folder


@pytest.mark.live
def test_dbg_6_live_the_agents_shell_cannot_read_the_database_or_a_debug_file(
    tmp_path: Path,
) -> None:
    base = Path(tempfile.mkdtemp(dir=tmp_path)).resolve()
    work, agentos = base / "work", base / "agentos"
    work.mkdir()
    agentos.mkdir()
    term = Terminal(base)
    term.agentos = agentos
    (agentos / "config.toml").write_text('model = "openai:gpt-test"\n')
    seed(term)
    (agentos / "debug.zip").write_text("zip-canary")
    folders = AllowedFolders([work], home=Path.home(), agentos_home=agentos)
    try:
        tool = asyncio.run(
            start_shell(folders, ShellConfig(), home=Path.home(), agentos_home=agentos)
        )
        command = f"cat '{agentos / 'agentos.db'}' '{agentos / 'debug.zip'}'; echo finished"
        output = asyncio.run(tool.run({"command": command}))
    finally:
        folders.close()
    assert "finished" in output.for_model
    assert output.for_model.count("deny") >= 1
    assert SECRET_TEXT not in output.for_model
    assert "zip-canary" not in output.for_model


@pytest.fixture
def new_york() -> Iterator[None]:
    """A machine that is not on UTC, so a time taken as local time would be wrong."""
    old = os.environ.get("TZ")
    os.environ["TZ"] = "America/New_York"
    time.tzset()
    yield
    if old is None:
        del os.environ["TZ"]
    else:
        os.environ["TZ"] = old
    time.tzset()


MIDNIGHT = int(datetime(2025, 12, 20, tzinfo=UTC).timestamp() * 1000)


@pytest.mark.usefixtures("new_york")
def test_dbg_1_a_since_date_means_midnight_utc_and_includes_that_moment(tmp_path: Path) -> None:
    term = configured(tmp_path)
    before, exact = seed(term, at=MIDNIGHT - 1000), seed(term, at=MIDNIGHT)
    assert export(term, "--since", "2025-12-20", "--out", "out.zip") == 0
    timeline = read_zip(tmp_path / "out.zip")["timeline.md"]
    assert str(exact) in timeline
    assert str(before) not in timeline


def test_dbg_1_a_since_time_with_an_offset_is_taken_as_given(tmp_path: Path) -> None:
    term = configured(tmp_path)
    early, late = seed(term, at=MIDNIGHT - 1000), seed(term, at=MIDNIGHT + 1000)
    assert export(term, "--since", "2025-12-20T02:00+02:00", "--out", "out.zip") == 0
    timeline = read_zip(tmp_path / "out.zip")["timeline.md"]
    assert str(late) in timeline
    assert str(early) not in timeline


def test_dbg_1_the_last_1000_is_the_most_that_can_be_asked_for(tmp_path: Path) -> None:
    term = configured(tmp_path)
    seed(term)
    assert export(term, "--last", "1000", "--out", "out.zip") == 0


def test_dbg_1_only_the_chosen_tasks_log_lines_are_in_the_zip_with_their_task_and_step(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    mine = seed(term, at=BASE)
    seed(term, "the other task", at=BASE + DAY)
    term.answers = ["yes"]
    assert export(term, "--task", str(mine), "--full", "--out", "out.zip") == 0
    records = [
        json.loads(line) for line in read_zip(tmp_path / "out.zip")["events.jsonl"].splitlines()
    ]
    logs = [r for r in records if r["source"] == "log"]
    assert [(r["task"], r["step"]) for r in logs] == [(str(mine), 2)]


def test_dbg_4_a_key_named_in_the_config_is_removed_wherever_it_is_found(tmp_path: Path) -> None:
    config = 'model = "openai:gpt-test"\n[secrets]\nopenai = "PROVIDER_LOGIN_VALUE"\n'
    term = configured(tmp_path, config, PROVIDER_LOGIN_VALUE="custom-0123456789abcdef-key")
    task = seed(term)
    audit = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    audit.append(
        AuditEvent(
            uuid7(), Timestamp(BASE + 1), UserId.local(), task, Actor("agent", "a"), "note", "ok",
            {"tool": "custom-0123456789abcdef-key"},
        )
    )  # fmt: skip
    audit.close()
    assert export(term, "--out", "out.zip") == 0
    assert all(
        "custom-0123456789abcdef-key" not in t for t in read_zip(tmp_path / "out.zip").values()
    )


def test_dbg_4_a_key_kept_in_dot_env_in_development_mode_is_removed(tmp_path: Path) -> None:
    config = 'mode = "development"\nmodel = "openai:gpt-test"\n'
    term = configured(tmp_path, config)
    del term.environ["OPENAI_API_KEY"]
    (tmp_path / ".env").write_text("OPENAI_API_KEY=dotenv-0123456789abcdef-key\n")
    task = seed(term)
    audit = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    audit.append(
        AuditEvent(
            uuid7(), Timestamp(BASE + 1), UserId.local(), task, Actor("agent", "a"), "note", "ok",
            {"tool": "dotenv-0123456789abcdef-key"},
        )
    )  # fmt: skip
    audit.close()
    assert export(term, "--out", "out.zip") == 0
    assert all(
        "dotenv-0123456789abcdef-key" not in t for t in read_zip(tmp_path / "out.zip").values()
    )


def test_dbg_4_environment_json_lists_connectors_folders_and_versions(tmp_path: Path) -> None:
    config = CONFIG_WITH_CONNECTORS
    term = configured(tmp_path, config)
    seed(term)
    assert export(term, "--out", "out.zip") == 0
    data = json.loads(read_zip(tmp_path / "out.zip")["environment.json"])
    assert data["connectors"] == ["calendar", "gmail"]
    assert data["folders"] == ["~/work", "~/notes"]
    assert data["agentos_version"] == version("agentos")
    assert data["python_version"] == platform.python_version()
    assert data["platform"] == platform.platform()


def test_dbg_1_without_a_config_file_the_export_still_works_and_names_nothing_on(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path)
    term.agentos.mkdir(mode=0o700)
    seed(term)
    assert export(term, "--out", "out.zip") == 0
    files = read_zip(tmp_path / "out.zip")
    data = json.loads(files["environment.json"])
    assert (data["connectors"], data["folders"]) == ([], [])
    assert "could not be read" not in files["config.redacted.toml"]


def test_dbg_1_a_config_that_is_not_toml_is_left_out_but_the_export_still_works(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path, "this is = = not toml")
    seed(term)
    assert export(term, "--out", "out.zip") == 0
    files = read_zip(tmp_path / "out.zip")
    assert "could not be read" in files["config.redacted.toml"]
    assert json.loads(files["environment.json"])["folders"] == []


def test_dbg_1_the_readme_names_the_level_and_the_files(tmp_path: Path) -> None:
    term = configured(tmp_path)
    seed(term)
    export(term, "--out", "out.zip")
    readme = read_zip(tmp_path / "out.zip")["README.txt"]
    assert "Level: summary" in readme
    assert all(name in readme for name in FILES - {"README.txt"})


def test_dbg_5_each_file_in_the_zip_is_compressed_private_and_dated_now(tmp_path: Path) -> None:
    term = configured(tmp_path)
    seed(term)
    export(term, "--out", "out.zip")
    with zipfile.ZipFile(tmp_path / "out.zip") as archive:
        infos = archive.infolist()
    assert {i.filename for i in infos} == FILES
    for info in infos:
        assert info.compress_type == zipfile.ZIP_DEFLATED
        assert stat.S_IMODE(info.external_attr >> 16) == 0o600
        assert info.date_time[0] >= datetime.now(UTC).year


@pytest.mark.usefixtures("new_york")
def test_dbg_5_the_default_file_name_is_the_current_time_in_utc(tmp_path: Path) -> None:
    term = configured(tmp_path)
    seed(term)
    export(term)
    (zip_path,) = written(term)
    stamp = datetime.strptime(zip_path.stem, "agentos-debug-%Y%m%d-%H%M%S").replace(tzinfo=UTC)
    assert abs((datetime.now(UTC) - stamp).total_seconds()) < 60


def test_dbg_5_the_refusals_name_the_file(tmp_path: Path) -> None:
    term = configured(tmp_path)
    seed(term)
    (tmp_path / "out.zip").write_text("x")
    export(term, "--out", "out.zip")
    export(term, "--out", "nowhere/new.zip")
    assert "out.zip" in term.err[0]
    assert "nowhere" in term.err[1]
