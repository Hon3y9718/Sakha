"""Acceptance tests for the device store (SRV 2-6)."""

import sqlite3
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.core.devices import (
    DeviceKind,
    DeviceNameError,
    DeviceSettingError,
    DeviceStoreError,
    hash_credential,
)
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


# WRD 5, 14: per-device look and assistant settings

LOOKS = ("concierge", "command", "studio", "midnight", "clear", "atelier", "grove", "signal")


def test_wrd_5_a_new_device_starts_with_the_default_look_and_assistant(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    token = pair(store)
    found = store.lookup(token)
    assert found is not None
    assert (found.theme, found.mode, found.layout) == ("concierge", "system", "sidebar")
    assert (found.assistant_name, found.character) == ("AgentOS", "clay")
    [listed] = store.list_devices()
    assert (listed.theme, listed.mode, listed.layout) == ("concierge", "system", "sidebar")
    assert (listed.assistant_name, listed.character) == ("AgentOS", "clay")


def test_wrd_5_every_allowed_theme_mode_and_layout_can_be_saved(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    token = pair(store)
    for theme in LOOKS:
        for mode in ("system", "light", "dark"):
            for layout in ("sidebar", "rail"):
                assert store.set_look("laptop", theme, mode, layout)
                found = store.lookup(token)
                assert found is not None
                assert (found.theme, found.mode, found.layout) == (theme, mode, layout)


def test_wrd_5_a_look_is_saved_for_one_device_only(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    pair(store, "laptop")
    other = pair(store, "phone")
    store.set_look("laptop", "grove", "dark", "rail")
    store.set_assistant("laptop", "Jarvis", "none")
    found = store.lookup(other)
    assert found is not None
    assert (found.theme, found.mode, found.layout) == ("concierge", "system", "sidebar")
    assert (found.assistant_name, found.character) == ("AgentOS", "clay")


def test_wrd_5_settings_survive_reopening_the_store(tmp_path: Path) -> None:
    store, clock = make(tmp_path)
    token = pair(store)
    store.set_look("laptop", "signal", "light", "rail")
    store.set_assistant("laptop", "Muse", "none")
    store.close()
    found = SqliteDeviceStore(tmp_path / "agentos.db", clock).lookup(token)
    assert found is not None
    assert (found.theme, found.mode, found.layout) == ("signal", "light", "rail")
    assert (found.assistant_name, found.character) == ("Muse", "none")


def test_wrd_5_a_store_made_before_the_settings_existed_still_works(tmp_path: Path) -> None:
    path = tmp_path / "agentos.db"
    old = sqlite3.connect(path)
    old.executescript(
        """
        CREATE TABLE pairing_codes (code_hash TEXT PRIMARY KEY, name TEXT NOT NULL,
            kind TEXT NOT NULL, created_at INTEGER NOT NULL);
        CREATE TABLE devices (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            kind TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE, paired_at INTEGER NOT NULL,
            last_seen INTEGER, revoked_at INTEGER);
        """
    )
    old.execute(
        "INSERT INTO devices (name, kind, token_hash, paired_at) VALUES (?, ?, ?, ?)",
        ("laptop", "device", hash_credential("tok"), T0),
    )
    old.commit()
    old.close()
    store = SqliteDeviceStore(path, FixedClock(Timestamp(T0)))
    found = store.lookup("tok")
    assert found is not None
    assert (found.theme, found.mode, found.layout) == ("concierge", "system", "sidebar")
    assert store.set_look("laptop", "atelier", "dark", "rail")


def test_wrd_5_saving_for_an_unknown_or_revoked_device_changes_nothing(tmp_path: Path) -> None:
    store, _ = make(tmp_path)
    pair(store)
    assert not store.set_look("ghost", "grove", "dark", "rail")
    assert not store.set_assistant("ghost", "Muse", "none")
    store.revoke("laptop")
    assert not store.set_look("laptop", "grove", "dark", "rail")


@given(st.text(max_size=60))
@settings(max_examples=60)
def test_wrd_5_only_the_exact_allowed_values_are_saved(text: str) -> None:
    with tempfile.TemporaryDirectory() as d:
        store, _ = make(Path(d))
        token = pair(store)
        for args in (
            (text, "dark", "rail"),
            ("grove", text, "rail"),
            ("grove", "dark", text),
        ):
            allowed = (
                args[0] in LOOKS and args[1] in ("system", "light", "dark")
                and args[2] in ("sidebar", "rail")
            )  # fmt: skip
            if allowed:
                continue
            with pytest.raises(DeviceSettingError):
                store.set_look("laptop", *args)
        found = store.lookup(token)
        assert found is not None
        assert (found.theme, found.mode, found.layout) == ("concierge", "system", "sidebar")


@given(st.text(max_size=60))
@settings(max_examples=60)
def test_wrd_14_only_a_clean_name_of_1_to_40_characters_is_saved(text: str) -> None:
    clean = 1 <= len(text) <= 40 and text == text.strip() and text.isprintable()
    with tempfile.TemporaryDirectory() as d:
        store, _ = make(Path(d))
        token = pair(store)
        if clean:
            assert store.set_assistant("laptop", text, "clay")
            kept = store.lookup(token)
            assert kept is not None
            assert kept.assistant_name == text
        else:
            with pytest.raises(DeviceSettingError):
                store.set_assistant("laptop", text, "clay")
            kept = store.lookup(token)
            assert kept is not None
            assert kept.assistant_name == "AgentOS"


@pytest.mark.parametrize("character", ["", "Clay", " clay", "clay ", "robot", "none\n", "x" * 100])
def test_wrd_14_a_character_other_than_clay_or_none_is_refused(
    tmp_path: Path, character: str
) -> None:
    store, _ = make(tmp_path)
    token = pair(store)
    with pytest.raises(DeviceSettingError):
        store.set_assistant("laptop", "Muse", character)
    found = store.lookup(token)
    assert found is not None
    assert (found.assistant_name, found.character) == ("AgentOS", "clay")
