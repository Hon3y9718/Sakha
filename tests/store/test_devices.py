"""Acceptance tests for the device store (SRV 2-6)."""

import sqlite3
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.core.devices import DeviceKind, DeviceNameError, DeviceStoreError
from agentos.core.time import Timestamp
from agentos.store.devices import SqliteDeviceStore
from tests.support.clock import FixedClock

T0 = 1_766_000_000_000
MINUTE = 60_000


def make(tmp_path: Path) -> tuple[SqliteDeviceStore, FixedClock]:
    clock = FixedClock(Timestamp(T0))
    return SqliteDeviceStore(tmp_path / "agentos.db", clock), clock


def pair(
    store: SqliteDeviceStore, name: str = "laptop", kind: DeviceKind = DeviceKind.DEVICE
) -> str:
    paired = store.redeem_code(store.create_pairing_code(name, kind))
    assert paired is not None
    return paired.token


# SRV 2


def test_srv_2_a_code_gives_a_working_token_with_the_name_and_kind(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    code = store.create_pairing_code("laptop", DeviceKind.CLIENT)
    paired = store.redeem_code(code)
    assert paired is not None
    assert (paired.name, paired.kind) == ("laptop", DeviceKind.CLIENT)
    found = store.lookup(paired.token)
    assert found is not None
    assert (found.name, found.kind) == ("laptop", DeviceKind.CLIENT)


def test_srv_2_a_code_of_another_kind_than_asked_for_is_refused_and_stays_valid(
    tmp_path: Path,
) -> None:
    store, _ = make(tmp_path)
    code = store.create_pairing_code("laptop", DeviceKind.CLIENT)
    assert store.redeem_code(code, DeviceKind.DEVICE) is None
    paired = store.redeem_code(code, DeviceKind.CLIENT)
    assert paired is not None
    assert paired.kind is DeviceKind.CLIENT


def test_srv_2_a_code_works_once(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    code = store.create_pairing_code("laptop", DeviceKind.DEVICE)
    assert store.redeem_code(code) is not None
    assert store.redeem_code(code) is None


def test_srv_2_a_code_works_until_ten_minutes_after_it_was_made(tmp_path: Path) -> None:
    store, clock = make(tmp_path)
    code = store.create_pairing_code("a", DeviceKind.DEVICE)
    clock.advance(10 * MINUTE)
    assert store.redeem_code(code) is None
    code = store.create_pairing_code("a", DeviceKind.DEVICE)
    clock.advance(10 * MINUTE - 1)
    assert store.redeem_code(code) is not None


@given(st.text(max_size=20))
@settings(max_examples=30)
def test_srv_2_a_guessed_code_never_pairs(guess: str) -> None:
    with tempfile.TemporaryDirectory() as d:
        store, _ = make(Path(d))
        real = store.create_pairing_code("a", DeviceKind.DEVICE)
        if guess != real:
            assert store.redeem_code(guess) is None


def test_srv_2_two_devices_get_different_tokens(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    assert pair(store, "a") != pair(store, "b")


def test_srv_2_a_wrong_token_is_not_found(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    token = pair(store)
    assert store.lookup(token + "x") is None
    assert store.lookup("") is None


# SRV 4


def test_srv_4_list_shows_name_kind_paired_and_last_seen(tmp_path: Path) -> None:
    store, clock = make(tmp_path)
    token = pair(store, "phone", DeviceKind.DEVICE)
    pair(store, "script", DeviceKind.CLIENT)
    clock.advance(5 * MINUTE)
    store.lookup(token)
    devices = {d.name: d for d in store.list_devices()}
    assert set(devices) == {"phone", "script"}
    assert devices["phone"].kind is DeviceKind.DEVICE
    assert devices["phone"].paired_at == Timestamp(T0)
    assert devices["phone"].last_seen == Timestamp(T0 + 5 * MINUTE)
    assert devices["script"].last_seen is None


def test_srv_4_revoking_takes_effect_for_the_very_next_lookup(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    token = pair(store, "phone")
    other = pair(store, "tablet")
    assert store.lookup(token) is not None
    assert store.revoke("phone") is True
    assert store.lookup(token) is None
    assert store.lookup(other) is not None
    assert [d.name for d in store.list_devices()] == ["tablet"]


def test_srv_4_revoking_an_unknown_or_already_revoked_name_changes_nothing(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    pair(store, "phone")
    assert store.revoke("nope") is False
    assert store.revoke("phone") is True
    assert store.revoke("phone") is False


def test_srv_4_a_revoked_name_can_be_paired_again_with_a_new_token(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    old = pair(store, "phone")
    store.revoke("phone")
    new = pair(store, "phone")
    assert store.lookup(old) is None
    assert store.lookup(new) is not None


def test_srv_4_devices_survive_reopening_the_file(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    token = pair(store, "phone")
    again, _ = make(tmp_path)
    assert again.lookup(token) is not None


# names are unique among active devices


def test_srv_2_a_second_code_for_an_active_name_is_refused(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    pair(store, "phone")
    with pytest.raises(DeviceStoreError):
        store.create_pairing_code("phone", DeviceKind.DEVICE)


def test_srv_2_two_open_codes_for_one_name_make_only_one_device(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    first = store.create_pairing_code("phone", DeviceKind.DEVICE)
    second = store.create_pairing_code("phone", DeviceKind.DEVICE)
    assert store.redeem_code(first) is not None
    with pytest.raises(DeviceStoreError):
        store.redeem_code(second)
    assert len(store.list_devices()) == 1


# SRV 6


def test_srv_6_a_bad_name_is_refused(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    with pytest.raises(DeviceNameError):
        store.create_pairing_code("a\nb", DeviceKind.DEVICE)
    with pytest.raises(DeviceNameError):
        store.revoke("a" + chr(0x202E) + "b")


# SRV 5


def test_srv_5_neither_token_nor_code_is_in_the_database_file(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    code = store.create_pairing_code("phone", DeviceKind.DEVICE)
    waiting = store.create_pairing_code("tablet", DeviceKind.DEVICE)
    paired = store.redeem_code(code)
    assert paired is not None
    store.lookup(paired.token)
    raw = b"".join(p.read_bytes() for p in tmp_path.glob("agentos.db*"))
    for secret in (code, waiting, paired.token):
        assert secret.encode() not in raw


def test_srv_5_errors_never_contain_the_code(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    first = store.create_pairing_code("phone", DeviceKind.DEVICE)
    second = store.create_pairing_code("phone", DeviceKind.DEVICE)
    store.redeem_code(first)
    with pytest.raises(DeviceStoreError) as error:
        store.redeem_code(second)
    assert second not in str(error.value)


def test_srv_5_the_file_is_private_to_its_owner(tmp_path: Path) -> None:
    make(tmp_path)
    assert (tmp_path / "agentos.db").stat().st_mode & 0o077 == 0


def test_srv_5_an_unopenable_file_raises_the_store_error(tmp_path: Path) -> None:
    bad = tmp_path / "agentos.db"
    bad.mkdir()
    with pytest.raises(DeviceStoreError):
        SqliteDeviceStore(bad, FixedClock(Timestamp(T0)))


def test_srv_5_a_broken_database_raises_the_store_error_not_a_raw_one(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    db = sqlite3.connect(tmp_path / "agentos.db")
    db.execute("DROP TABLE devices")
    db.commit()
    db.close()
    with pytest.raises(DeviceStoreError):
        store.list_devices()


def test_srv_4_a_lookup_returns_when_the_device_was_paired_and_that_it_was_seen_now(
    tmp_path: Path,
) -> None:
    store, clock = make(tmp_path)
    token = pair(store, "phone")
    clock.advance(3 * MINUTE)
    found = store.lookup(token)
    assert found is not None
    assert found.paired_at == Timestamp(T0)
    assert found.last_seen == Timestamp(T0 + 3 * MINUTE)
