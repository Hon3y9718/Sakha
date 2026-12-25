"""Acceptance tests for `agentos devices` and `agentos monitor` (docs/PLAN.md, SRV 2, 4, 23)."""

import logging
import re
from pathlib import Path

import pytest

from agentos.cli.commands import USAGE
from agentos.cli.usage import command_usage
from agentos.core.ids import UserId
from agentos.core.logctx import log_event
from agentos.core.secrets import Redactor
from agentos.core.task import Channel, Failed, Task, UserCommand
from agentos.core.time import SystemClock
from agentos.store.audit import SqliteAuditLog
from agentos.store.logs import SqliteLogHandler
from agentos.store.tasks import SqliteTaskStore
from tests.server.harness import Server, serving
from tests.support.terminal import Terminal, configured

pytestmark = pytest.mark.anyio

CODE = re.compile(r"[A-Z2-9]{8}")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def add(term: Terminal, name: str, kind: str = "device") -> str:
    term.out.clear()
    assert term.run("devices", "add", name, "--kind", kind) == 0
    found = CODE.search(term.out[0])
    assert found is not None
    return found.group()


async def pair(server: Server, code: str) -> str:
    response = await server.request("POST", "/pair", json={"code": code})
    return str(response.json()["token"])


def everything_written(term: Terminal) -> list[str]:
    """Each audit event and log row, and the raw bytes of every database file, as text."""
    audit = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    logs = SqliteLogHandler(term.agentos / "agentos.db", Redactor([]))
    try:
        written = [repr(event) for event in audit.without_task()]
        written += [repr(row) for row in logs.recent(None, None, 1000)]
    finally:
        audit.close()
        logs.close()
    written += [path.read_bytes().decode("latin-1") for path in term.agentos.glob("*.db")]
    return written


def test_srv_2_adding_a_device_prints_the_code_and_how_long_it_lasts(tmp_path: Path) -> None:
    term = configured(tmp_path)
    code = add(term, "laptop")
    assert term.out == [
        f"pairing code for laptop: {code}",
        "it works once and is valid for 10 minutes",
    ]
    assert term.err == []


def test_srv_2_the_code_is_never_written_to_the_audit_log_the_logs_or_the_database(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    code = add(term, "laptop")
    written = everything_written(term)
    assert any("device_pairing_started" in text and "laptop" in text for text in written)
    audit = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    try:
        started = [e for e in audit.without_task() if e.kind == "device_pairing_started"]
    finally:
        audit.close()
    assert [(e.outcome, e.detail) for e in started] == [
        ("ok", {"name": "laptop", "kind": "device"})
    ]
    assert not any(code in text for text in written)


def test_srv_2_a_bad_name_or_kind_is_refused_and_no_code_is_printed(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert term.run("devices", "add", " padded", "--kind", "device") == 2
    assert term.run("devices", "add", "phone", "--kind", "robot") == 2
    assert command_usage("devices") in term.err
    assert USAGE not in "\n".join(term.err)
    assert term.out == []


async def test_srv_2_the_code_pairs_a_device_once_and_a_second_use_fails(tmp_path: Path) -> None:
    term = configured(tmp_path)
    code = add(term, "laptop")
    async with serving(term.agentos) as server:
        first = await server.request("POST", "/pair", json={"code": code})
        second = await server.request("POST", "/pair", json={"code": code})
        again = term.run("devices", "add", "laptop", "--kind", "device")
    assert (first.status_code, first.json()["name"], first.json()["kind"]) == (
        200,
        "laptop",
        "device",
    )
    assert second.status_code == 401
    assert again == 1  # the name is taken while the device is paired


async def test_srv_4_list_shows_name_kind_paired_and_last_seen(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert term.run("devices", "list") == 0
    assert term.out == ["no devices are paired"]
    async with serving(term.agentos) as server:
        token = await pair(server, add(term, "laptop"))
        await pair(server, add(term, "script", "client"))
        term.out.clear()
        assert term.run("devices", "list") == 0
        laptop, script = term.out
        assert re.fullmatch(r"laptop  device  paired [\d-]+ [\d:]+  last seen never", laptop)
        assert re.fullmatch(r"script  client  paired [\d-]+ [\d:]+  last seen never", script)
        await server.request("GET", "/tasks", token)
        term.out.clear()
        term.run("devices", "list")
        assert re.fullmatch(
            r"laptop  device  paired [\d-]+ [\d:]+  last seen [\d-]+ [\d:]+", term.out[0]
        )
    assert token not in term.printed


async def test_srv_4_revoking_a_device_stops_its_next_request_and_is_audited(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    async with serving(term.agentos) as server:
        token = await pair(server, add(term, "laptop"))
        assert (await server.request("GET", "/tasks", token)).status_code == 200
        term.out.clear()
        assert term.run("devices", "revoke", "laptop") == 0
        assert term.out == ["revoked laptop"]
        assert (await server.request("GET", "/tasks", token)).status_code == 401
    audit = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    try:
        events = audit.without_task()
    finally:
        audit.close()
    revoked = [e for e in events if e.kind == "device_revoked"]
    assert [(e.actor.kind, e.outcome, e.detail) for e in revoked] == [
        ("user", "ok", {"name": "laptop"})
    ]
    assert token not in repr(events)


def test_srv_4_revoking_a_name_nobody_has_says_so(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert term.run("devices", "revoke", "ghost") == 1
    assert "no paired device is named ghost" in term.err[0]
    assert term.run("devices", "revoke", "bad\nname") == 2


def test_srv_23_monitor_prints_the_figures_the_stores_hold_and_none_only_a_server_knows(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    clock = SystemClock()
    store = SqliteTaskStore(term.agentos / "agentos.db", Redactor([]))
    task = Task.new(UserId.local(), UserCommand(Channel.API), "do it", clock)
    store.insert(task)
    store.finish(task.finish(Failed("because"), clock))
    store.close()
    logs = SqliteLogHandler(term.agentos / "agentos.db", Redactor([]))
    logger = logging.getLogger("agentos.test.monitor")
    logger.addHandler(logs)
    logger.setLevel(logging.INFO)
    log_event(logger, "model_call", tokens_in=7, tokens_out=3)
    logger.removeHandler(logs)
    logs.close()
    assert term.run("monitor") == 0
    assert any(line.startswith("model calls in 24h: 1 (7 tokens in, 3 out") for line in term.out)
    assert "tasks in 24h: 0 succeeded, 1 failed, 0 cancelled" in term.out
    assert any(line.startswith("spend: $0.00 today") for line in term.out)
    assert not any(line.startswith(("uptime", "shell sandbox", "pending")) for line in term.out)
