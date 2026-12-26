"""Acceptance tests for `agentos pair` (docs/PLAN.md, WIZ 13)."""

import re
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import pytest

from agentos.cli.pair import pair
from agentos.core.devices import PAIRING_CODE_TTL_MILLIS, DeviceKind
from agentos.core.ids import UserId
from agentos.core.secrets import Redactor
from agentos.core.time import Timestamp
from agentos.store.audit import SqliteAuditLog
from agentos.store.devices import SqliteDeviceStore
from tests.support.qrdecode import decode_text
from tests.support.terminal import CONFIG, Terminal, configured

CODE = re.compile(r"[A-Z2-9]{8}")
PHONE_URL = "http://100.101.102.103:8765"


class FakeClock:
    def __init__(self) -> None:
        self.millis = 1_000_000

    def now(self) -> Timestamp:
        return Timestamp(self.millis)


def code_of(term: Terminal) -> str:
    found = CODE.search(term.out[0])
    assert found is not None
    return found.group()


def redeem(term: Terminal, code: str, clock: FakeClock) -> None:
    with closing(SqliteDeviceStore(term.agentos / "devices.db", clock)) as devices:
        assert devices.redeem_code(code) is not None


def waits_until_paired(term: Terminal, server: str | None, name: str = "phone") -> int:
    clock = FakeClock()

    def sleep(seconds: float) -> None:
        clock.millis += int(seconds * 1000)
        redeem(term, code_of(term), clock)

    return pair(term.env(), name, server, clock, sleep)


def test_wiz_13_pair_prints_the_code_and_how_long_it_lasts_and_says_when_paired(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    assert waits_until_paired(term, None) == 0
    assert re.fullmatch(r"pairing code for phone: [A-Z2-9]{8}", term.out[0])
    assert "valid for 10 minutes" in term.out[1]
    assert term.out[-1] == "phone is paired"


def test_wiz_13_the_code_works_once_for_a_device_and_is_audited(tmp_path: Path) -> None:
    term = configured(tmp_path)
    waits_until_paired(term, None)
    code = code_of(term)
    with closing(SqliteDeviceStore(term.agentos / "devices.db", FakeClock())) as devices:
        assert [d.kind for d in devices.list_devices()] == [DeviceKind.DEVICE]
        assert devices.redeem_code(code) is None
    audit = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    try:
        events = [e for e in audit.without_task() if e.kind == "device_pairing_started"]
    finally:
        audit.close()
    assert [e.detail for e in events] == [{"name": "phone", "kind": "device"}]
    assert events[0].user == UserId.local()
    assert code not in repr(events)


def test_wiz_13_a_loopback_server_gets_a_hint_instead_of_a_qr_code(tmp_path: Path) -> None:
    term = configured(tmp_path)
    waits_until_paired(term, None)
    assert any("--server" in line for line in term.out)
    assert not any("\u2580" in line or "\u2588" in line for line in term.out)


def test_wiz_13_a_server_address_gives_a_qr_code_that_decodes_to_the_pairing_link(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    waits_until_paired(term, PHONE_URL)
    drawing = next(line for line in term.out if "\u2588" in line or "\u2580" in line)
    payload = decode_text(drawing).decode()
    assert payload == f"agentos://pair?server={quote(PHONE_URL, safe='')}&code={code_of(term)}"
    query = parse_qs(urlsplit(payload).query)
    assert query["server"] == [PHONE_URL]


def test_wiz_13_a_listen_address_that_is_not_loopback_gives_a_qr_code(tmp_path: Path) -> None:
    term = configured(tmp_path, CONFIG + '[server]\nlisten = "100.64.1.2"\nport = 9000\n')
    waits_until_paired(term, None)
    drawing = next(line for line in term.out if "\u2588" in line or "\u2580" in line)
    assert b"server=http%3A%2F%2F100.64.1.2%3A9000" in decode_text(drawing)


def test_wiz_13_an_unused_code_is_reported_expired_with_exit_1(tmp_path: Path) -> None:
    term = configured(tmp_path)
    clock = FakeClock()
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        clock.millis += PAIRING_CODE_TTL_MILLIS // 2

    assert pair(term.env(), "phone", None, clock, sleep) == 1
    assert term.err == ["the code expired; run agentos pair again"]
    assert len(slept) == 2


def test_wiz_13_ctrl_c_stops_waiting_and_the_code_still_works(tmp_path: Path) -> None:
    term = configured(tmp_path)

    def sleep(seconds: float) -> None:
        raise KeyboardInterrupt

    assert pair(term.env(), "phone", None, FakeClock(), sleep) == 130
    assert "still works until it expires" in term.out[-1]
    redeem(term, code_of(term), FakeClock())


def test_wiz_13_a_public_plain_http_address_is_refused_before_any_code_is_made(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    assert term.run("pair", "phone", "--server", "http://example.com") == 2
    assert "plain http" in term.err[0]
    assert term.out == []


def test_wiz_13_a_program_is_refused_and_pointed_to_devices_add(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert term.run("pair", "bot", "--kind", "client") == 2
    assert "agentos devices add NAME --kind client" in term.err[0]
    assert term.out == []


@pytest.mark.parametrize(
    ("argv", "reason"),
    [
        (["pair"], "pair needs a NAME"),
        (["pair", "a", "b"], "pair takes NAME and an optional --server URL"),
        (["pair", "a", "--server"], "pair takes NAME and an optional --server URL"),
    ],
)
def test_wiz_13_wrong_arguments_say_what_is_wrong(
    tmp_path: Path, argv: list[str], reason: str
) -> None:
    term = configured(tmp_path)
    assert term.run(*argv) == 2
    assert term.err[0] == reason
    assert term.err[1].startswith("usage: agentos pair")


def test_wiz_13_a_bad_device_name_is_refused(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert term.run("pair", "bad ") == 2
    assert term.out == []


def test_wiz_13_help_shows_the_usage_and_an_example(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert term.run("pair", "--help") == 0
    assert "agentos pair NAME [--server URL]" in term.out[0]
    assert "example: agentos pair phone --server http://100.101.102.103:8765" in term.out[0]
