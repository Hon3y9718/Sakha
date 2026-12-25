"""Acceptance tests for `agentos orders` and `/orders` (docs/PLAN.md, SCHED 9, 10, 24, 25)."""

import asyncio
import re
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agentos.cli.confirm import ConfirmScreen
from agentos.cli.home import prepare_home
from agentos.cli.orders import machine_zone, run_orders
from agentos.cli.runtime import Runtime, build_runtime
from agentos.core.config import parse_config
from agentos.core.ids import UserId
from agentos.core.orders import RunOutcome, StandingOrder
from agentos.core.secrets import Redactor, Secret
from agentos.core.task import Cancelled
from agentos.core.time import Timestamp
from agentos.store.audit import SqliteAuditLog
from agentos.store.orders import SqliteOrderStore
from tests.cli.test_app_skills import answer, command
from tests.cli.test_scheduler import at, seed_and_fake
from tests.support.chat import Chat, drive, until
from tests.support.clock import FixedClock
from tests.support.replies import Held, text_reply
from tests.support.terminal import FAKE_RUNNER, KEY, Terminal, configured
from tests.support.transport import FixtureTransport

RLO = chr(0x202E)
ESC = chr(0x1B)
NOW = Timestamp(int(datetime(2026, 12, 24, 12, 0, tzinfo=UTC).timestamp()) * 1000)  # a Thursday
SCHEDULE = "every weekday at 09:00"
TIMES = re.compile(r"^\s+(\d{4}-\d{2}-\d{2} \d{2}:\d{2})$", re.MULTILINE)
CHAT_CONFIG = 'model = "openai:gpt-test"\n[files]\nallowed = ["{work}"]\n'


def term_in(tmp_path: Path, *answers: str, interactive: bool = True) -> Terminal:
    term = configured(tmp_path, TZ="Europe/Berlin")
    term.answers = list(answers)
    term.interactive = interactive
    return term


def orders(term: Terminal, *words: str, at: Timestamp = NOW) -> int:
    return run_orders(term.env(), list(words), FixedClock(at))


def stored(term: Terminal) -> list[str]:
    store = SqliteOrderStore(term.agentos / "agentos.db", Redactor([]))
    try:
        return [order.name for order in store.list(UserId.local())]
    finally:
        store.close()


def audited(term: Terminal) -> list[tuple[str, dict[str, object]]]:
    log = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    try:
        return [(e.kind, dict(e.detail)) for e in log.without_task() if e.kind.startswith("order_")]
    finally:
        log.close()


def add_one(term: Terminal, name: str = "morning", text: str = "read my mail") -> None:
    term.answers.insert(0, "y")
    assert orders(term, "add", name, SCHEDULE, text) == 0
    term.out.clear()
    term.err.clear()


# SCHED 24: adding


def test_sched_24_add_shows_the_schedule_zone_and_next_three_runs_then_adds_on_yes(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path, "y")
    assert orders(term, "add", "morning", SCHEDULE, "read my mail") == 0
    shown = "\n".join(term.out)
    assert "every weekday at 09:00" in shown
    assert "Europe/Berlin" in shown
    assert TIMES.findall(shown) == ["2026-12-25 09:00", "2026-12-28 09:00", "2026-12-29 09:00"]
    assert stored(term) == ["morning"]
    store = SqliteOrderStore(term.agentos / "agentos.db", Redactor([]))
    (order,) = store.list(UserId.local())
    store.close()
    assert (order.zone, order.enabled, order.text) == ("Europe/Berlin", True, "read my mail")


@pytest.mark.parametrize("answer_text", ["", "n", "no", "maybe"])
def test_sched_24_anything_but_yes_adds_nothing(tmp_path: Path, answer_text: str) -> None:
    term = term_in(tmp_path, answer_text)
    assert orders(term, "add", "morning", SCHEDULE, "read my mail") != 0
    assert stored(term) == []
    assert audited(term) == []


def test_sched_24_with_no_terminal_add_refuses_and_adds_nothing(tmp_path: Path) -> None:
    term = term_in(tmp_path, interactive=False)
    assert orders(term, "add", "morning", SCHEDULE, "read my mail") != 0
    assert "terminal" in "\n".join(term.err)
    assert stored(term) == []
    assert audited(term) == []


def test_sched_24_the_zone_comes_from_the_machine_and_falls_back_to_utc_with_a_notice(
    tmp_path: Path,
) -> None:
    zones = tmp_path / "usr" / "zoneinfo" / "Asia" / "Tokyo"
    zones.parent.mkdir(parents=True)
    zones.touch()
    link = tmp_path / "localtime"
    link.symlink_to(zones)
    assert machine_zone({"TZ": "America/New_York"}, link) == "America/New_York"
    assert machine_zone({}, link) == "Asia/Tokyo"
    assert machine_zone({"TZ": "Not/AZone"}, tmp_path / "missing") is None
    (tmp_path / "t").mkdir()
    term = configured(tmp_path / "t")
    term.answers = ["y"]
    nowhere = tmp_path / "missing"
    assert run_orders(term.env(), ["add", "m", SCHEDULE, "x"], FixedClock(NOW), nowhere) == 0
    assert "UTC" in term.printed
    (zone,) = {
        o.zone
        for o in SqliteOrderStore(term.agentos / "agentos.db", Redactor([])).list(UserId.local())
    }
    assert zone == "UTC"


def test_sched_24_a_bad_schedule_or_missing_part_is_a_usage_error_and_changes_nothing(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path)
    assert orders(term, "add", "morning", "sometimes", "read") == 2
    assert orders(term, "add", "morning", SCHEDULE) == 2
    assert orders(term, "add", "morning", "every 1 minute", "read") == 2
    assert stored(term) == []
    assert audited(term) == []


def test_sched_24_a_name_already_used_is_a_usage_error(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    add_one(term)
    assert orders(term, "add", "morning", SCHEDULE, "again") == 2
    assert stored(term) == ["morning"]


# SCHED 25: list, pause, resume, delete


def test_sched_25_list_shows_each_orders_facts(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    assert orders(term, "list") == 0
    assert term.out == ["no standing orders"]
    add_one(term, "morning")
    add_one(term, "weekly")
    assert orders(term, "pause", "weekly") == 0
    store = SqliteOrderStore(term.agentos / "agentos.db", Redactor([]))
    first = store.list(UserId.local())[0]
    store.record_run(first.id, NOW, RunOutcome.FAILED, 5, NOW)
    store.close()
    term.out.clear()
    assert orders(term, "list") == 0
    morning, weekly = term.out
    assert "morning" in morning
    assert "every weekday at 09:00" in morning
    assert "Europe/Berlin" in morning
    assert "paused" not in morning
    assert "2026-12-25 09:00" in morning
    assert "failed" in morning
    assert "paused" in weekly
    assert "2026-12-25" not in weekly
    assert "never" in weekly


def test_sched_25_pause_and_resume_change_one_order_and_resume_passes_its_time(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path)
    add_one(term, "morning")
    add_one(term, "weekly")
    assert orders(term, "pause", "morning") == 0
    store = SqliteOrderStore(term.agentos / "agentos.db", Redactor([]))
    enabled = {o.name: o.enabled for o in store.list(UserId.local())}
    assert enabled == {"morning": False, "weekly": True}
    assert orders(term, "resume", "morning", at=Timestamp(NOW.millis + 5000)) == 0
    (morning, _) = store.list(UserId.local())
    assert morning.enabled
    assert store.state(morning.id).resumed_at == Timestamp(NOW.millis + 5000)
    store.close()


def test_sched_25_delete_asks_first_and_defaults_to_no(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    add_one(term)
    term.answers = [""]
    assert orders(term, "delete", "morning") != 0
    assert stored(term) == ["morning"]
    term.answers = ["y"]
    assert orders(term, "delete", "morning") == 0
    assert stored(term) == []


def test_sched_25_delete_with_no_terminal_refuses(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    add_one(term)
    term.interactive = False
    assert orders(term, "delete", "morning") != 0
    assert stored(term) == ["morning"]


@pytest.mark.parametrize("action", ["pause", "resume", "delete"])
def test_sched_25_an_unknown_name_is_a_usage_error_and_is_printed_escaped(
    tmp_path: Path, action: str
) -> None:
    term = term_in(tmp_path)
    add_one(term)
    assert orders(term, action, f"nope{ESC}[31m{RLO}") == 2
    assert ESC not in term.printed
    assert RLO not in term.printed
    assert stored(term) == ["morning"]
    assert [kind for kind, _ in audited(term)] == ["order_created"]


def test_sched_25_other_words_are_a_usage_error(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    assert orders(term, "explode") == 2
    assert orders(term, "pause") == 2
    assert orders(term, "list", "extra") == 2


def test_sched_25_orders_works_from_the_agentos_command(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    assert term.run("orders") == 0
    assert term.out == ["no standing orders"]
    assert term.run("orders", "pause", "ghost") == 2


def test_sched_25_a_name_and_text_with_hidden_characters_are_not_accepted_or_printed_raw(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path, "y")
    code = orders(term, "add", f"a{RLO}b", SCHEDULE, f"text{ESC}[2J")
    assert code == 2
    assert RLO not in term.printed
    assert ESC not in term.printed
    assert stored(term) == []


# SCHED 10: audit before change


def test_sched_10_each_change_is_audited_with_who_what_and_the_text_without_secrets(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path)
    add_one(term, "morning", f"mail me about {KEY}")
    assert orders(term, "pause", "morning") == 0
    assert orders(term, "resume", "morning") == 0
    term.answers = ["y"]
    assert orders(term, "delete", "morning") == 0
    log = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    events = [e for e in log.without_task() if e.kind.startswith("order_")]
    log.close()
    assert [e.kind for e in events] == [
        "order_created",
        "order_paused",
        "order_resumed",
        "order_deleted",
    ]
    assert {(e.actor.kind, e.actor.name, e.outcome) for e in events} == {("user", "cli", "ok")}
    created = events[0].detail
    assert (created["name"], created["schedule"], created["zone"]) == (
        "morning",
        SCHEDULE,
        "Europe/Berlin",
    )
    assert KEY not in str(created["text"])
    assert "mail me about" in str(created["text"])
    assert all("text" not in e.detail for e in events[1:])
    assert len({str(e.detail["order"]) for e in events}) == 1


@pytest.mark.parametrize("action", ["add", "pause", "resume", "delete"])
def test_sched_10_if_the_audit_log_cannot_be_written_nothing_changes(
    tmp_path: Path, action: str
) -> None:
    term = term_in(tmp_path)
    add_one(term, "morning")
    if action == "resume":
        assert orders(term, "pause", "morning") == 0
    with sqlite3.connect(term.agentos / "agentos.db") as db:
        db.execute(
            "CREATE TRIGGER no_audit BEFORE INSERT ON audit_events "
            "BEGIN SELECT RAISE(ABORT, 'full'); END"
        )
    before = SqliteOrderStore(term.agentos / "agentos.db", Redactor([]))
    snapshot = before.list(UserId.local())
    before.close()
    term.answers = ["y"]
    words = {"add": ("add", "other", SCHEDULE, "x")}.get(action, (action, "morning"))
    assert term.run("orders", *words) == 1
    after = SqliteOrderStore(term.agentos / "agentos.db", Redactor([]))
    assert after.list(UserId.local()) == snapshot
    after.close()


# SCHED 9: the model can never reach orders


def test_sched_9_no_tool_the_runtime_offers_touches_orders(tmp_path: Path) -> None:
    runtime = asyncio.run(started(tmp_path))
    try:
        assert runtime.tool_names
        assert not any("order" in name or "schedule" in name for name in runtime.tool_names)
        assert not any("order" in name for name in runtime.registry.names())
    finally:
        runtime.close()


async def started(tmp_path: Path) -> Runtime:
    (tmp_path / "work").mkdir()
    home = tmp_path / "home"
    prepare_home(home)
    return await build_runtime(
        parse_config('model = "openai:gpt-test"\n[files]\nallowed = ["~/work"]\n'),
        home=home,
        user_home=tmp_path,
        key=Secret(KEY),
        transport=FixtureTransport(reply="{}"),
        trash=lambda _path: None,
        runner_command=[sys.executable, FAKE_RUNNER, "check_ok"],
    )


# the chat


def chat_orders(chat: Chat) -> list[str]:
    store = SqliteOrderStore(chat.home / "agentos.db", Redactor([]))
    try:
        return [o.name for o in store.list(chat.runtime.user)]
    finally:
        store.close()


def test_sched_25_the_chat_takes_the_same_words_and_asks_before_adding_or_deleting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Europe/Berlin")

    async def scenario(chat: Chat) -> None:
        await command(chat, f'/orders add "morning" "{SCHEDULE}" "read my mail"')
        words = await answer(chat, ConfirmScreen, "2")
        assert chat_orders(chat) == []
        assert "Add" in words
        shown = "\n".join(chat.texts("notice"))
        assert "Europe/Berlin" in shown
        assert len(TIMES.findall(shown)) == 3
        await command(chat, f'/orders add "morning" "{SCHEDULE}" "read my mail"')
        await answer(chat, ConfirmScreen, "1")
        await chat.pilot.pause(0.3)
        assert chat_orders(chat) == ["morning"]
        await command(chat, "/orders pause morning")
        await chat.pilot.pause(0.3)
        await command(chat, "/orders")
        await chat.pilot.pause(0.3)
        assert "paused" in chat.texts("notice")[-1]
        await command(chat, "/orders delete morning")
        await answer(chat, ConfirmScreen, "2")
        assert chat_orders(chat) == ["morning"]
        await command(chat, "/orders delete morning")
        await answer(chat, ConfirmScreen, "1")
        await chat.pilot.pause(0.3)
        assert chat_orders(chat) == []
        kinds = [e.kind for e in chat.runtime.audit.without_task() if e.kind.startswith("order_")]
        assert kinds == ["order_created", "order_paused", "order_deleted"]

    drive(tmp_path, scenario, config=CHAT_CONFIG)


def test_sched_25_the_chat_says_so_on_a_bad_name_or_schedule_and_changes_nothing(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await command(chat, "/orders pause ghost")
        await command(chat, '/orders add "x" "whenever" "do it"')
        await command(chat, '/orders add "unclosed')
        await chat.pilot.pause(0.3)
        notices = "\n".join(chat.texts("notice"))
        assert "ghost" in notices
        assert "schedule" in notices
        assert chat_orders(chat) == []
        assert not isinstance(chat.app.screen, ConfirmScreen)

    drive(tmp_path, scenario, config=CHAT_CONFIG)


# SCHED 22: the configured shortest interval


def test_sched_22_add_uses_the_shortest_interval_from_the_config(tmp_path: Path) -> None:
    config = CHAT_CONFIG.format(work=tmp_path / "work") + "[orders]\nmin_interval_minutes = 30\n"
    term = configured(tmp_path, config, TZ="Europe/Berlin")
    term.answers = ["y", "y"]
    assert orders(term, "add", "quick", "every 20 minutes", "x") == 2
    assert "minutes" in "\n".join(term.err)
    assert orders(term, "add", "slow", "every 30 minutes", "x") == 0
    assert stored(term) == ["slow"]


def test_sched_22_the_chat_add_uses_the_shortest_interval_from_the_config(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await command(chat, '/orders add "quick" "every 20 minutes" "x"')
        await chat.pilot.pause(0.3)
        assert not isinstance(chat.app.screen, ConfirmScreen)
        assert "minutes" in chat.texts("notice")[-1]
        assert chat_orders(chat) == []

    drive(tmp_path, scenario, config=CHAT_CONFIG + "[orders]\nmin_interval_minutes = 30\n")


# SCHED 23: the kill switch


def audited_pauses(term: Terminal) -> list[tuple[str, str]]:
    log = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    try:
        return [
            (e.actor.kind, e.actor.name) for e in log.without_task() if e.kind == "order_paused"
        ]
    finally:
        log.close()


def test_sched_23_pause_all_pauses_every_order_and_audits_each_as_the_users(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path)
    add_one(term, "morning")
    add_one(term, "weekly")
    assert orders(term, "pause", "--all") == 0
    store = SqliteOrderStore(term.agentos / "agentos.db", Redactor([]))
    assert [o.enabled for o in store.list(UserId.local())] == [False, False]
    store.close()
    assert audited_pauses(term) == [("user", "cli"), ("user", "cli")]


def test_sched_23_pause_all_with_no_orders_is_fine_and_changes_nothing(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    assert orders(term, "pause", "--all") == 0
    assert audited_pauses(term) == []


def test_sched_23_pause_all_leaves_an_already_paused_order_alone(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    add_one(term, "morning")
    assert orders(term, "pause", "morning") == 0
    assert orders(term, "pause", "--all") == 0
    assert len(audited_pauses(term)) == 1


def test_sched_23_the_chat_stop_pauses_every_order_and_cancels_runs_in_progress(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await until(lambda: len(chat.runtime.tasks.recent(chat.runtime.user, 5)) == 2, chat)
        await command(chat, "/orders stop")
        await until(
            lambda: all(
                t.status == Cancelled() for t in chat.runtime.tasks.recent(chat.runtime.user, 5)
            ),
            chat,
        )
        assert [o.name for o in chat_orders_full(chat)] == ["first", "second"]
        assert not any(o.enabled for o in chat_orders_full(chat))
        pauses = [e for e in chat.runtime.audit.without_task() if e.kind == "order_paused"]
        assert [(e.actor.kind, e.actor.name) for e in pauses] == [("user", "cli")] * 2

    drive(
        tmp_path,
        scenario,
        Held(text_reply("done")),
        app_class=seed_and_fake([("first", "a"), ("second", "b")], at(24, 9, 0, 30)),
    )


def chat_orders_full(chat: Chat) -> list[StandingOrder]:
    store = SqliteOrderStore(chat.home / "agentos.db", Redactor([]))
    try:
        return store.list(chat.runtime.user)
    finally:
        store.close()
