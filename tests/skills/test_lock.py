"""Acceptance tests for the skills lock file (docs/PLAN.md, CHAT 5)."""

import json
import stat
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.skills.lock import LockEntry, LockError, read_lock, write_lock

HASH = "ab" * 32
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def entry(name: str = "report", **changes: object) -> LockEntry:
    fields: dict[str, object] = {
        "name": name,
        "source": "/home/me/report",
        "commit": None,
        "hash": HASH,
        "enabled": True,
        "installed_at": 1_700_000_000_000,
    }
    return LockEntry.model_validate(fields | changes)


def test_chat_5_a_missing_lock_means_no_skills(tmp_path: Path) -> None:
    assert read_lock(tmp_path) == ()


def test_chat_5_what_is_written_is_read_back_in_every_field(tmp_path: Path) -> None:
    entries = (entry("a"), entry("b", commit=COMMIT, enabled=False, source="https://x.y/z.zip"))
    write_lock(tmp_path, entries)
    assert read_lock(tmp_path) == entries


def test_chat_5_the_lock_is_json_with_each_skills_name_source_commit_hash_state_and_time(
    tmp_path: Path,
) -> None:
    write_lock(tmp_path, [entry(commit=COMMIT)])
    saved = json.loads((tmp_path / "skills.lock").read_text())
    assert saved["skills"] == [
        {
            "name": "report",
            "source": "/home/me/report",
            "commit": COMMIT,
            "hash": HASH,
            "enabled": True,
            "installed_at": 1_700_000_000_000,
        }
    ]


def test_chat_5_the_lock_file_is_private_to_the_user_and_leaves_no_temporary_file(
    tmp_path: Path,
) -> None:
    write_lock(tmp_path, [entry()])
    write_lock(tmp_path, [entry(), entry("b")])
    assert stat.S_IMODE((tmp_path / "skills.lock").stat().st_mode) == 0o600
    assert [p.name for p in tmp_path.iterdir()] == ["skills.lock"]


def test_chat_5_a_write_that_fails_keeps_the_old_lock_whole(tmp_path: Path) -> None:
    write_lock(tmp_path, [entry("old")])
    before = (tmp_path / "skills.lock").read_bytes()
    tmp_path.chmod(0o500)
    try:
        with pytest.raises(LockError, match=r"skills\.lock"):
            write_lock(tmp_path, [entry("new")])
    finally:
        tmp_path.chmod(0o700)
    assert (tmp_path / "skills.lock").read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["skills.lock"]


def good_row(**changes: object) -> dict[str, object]:
    row: dict[str, object] = {
        "name": "report",
        "source": "/x",
        "commit": None,
        "hash": HASH,
        "enabled": True,
        "installed_at": 1,
    }
    return row | changes


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{",
        b"[]",
        b"null",
        b"\xff\xfe\x00",
        json.dumps({"skills": "no"}).encode(),
        json.dumps({"skills": [good_row()], "extra": 1}).encode(),
        json.dumps({"skills": [good_row(extra=1)]}).encode(),
        json.dumps({"skills": [good_row(name="Bad Name")]}).encode(),
        json.dumps({"skills": [good_row(hash="abc")]}).encode(),
        json.dumps({"skills": [good_row(commit="xyz")]}).encode(),
        json.dumps({"skills": [good_row(enabled="yes")]}).encode(),
        json.dumps({"skills": [good_row(installed_at="now")]}).encode(),
        json.dumps({"skills": [good_row(source="a\x1b[2Jb")]}).encode(),
        json.dumps({"skills": [good_row(source="a\u202eb")]}).encode(),
        json.dumps({"skills": [{k: v for k, v in good_row().items() if k != "hash"}]}).encode(),
        json.dumps({"skills": [good_row(), good_row()]}).encode(),
    ],
)
def test_chat_5_a_damaged_lock_is_one_error_that_names_the_file(
    tmp_path: Path, content: bytes
) -> None:
    (tmp_path / "skills.lock").write_bytes(content)
    with pytest.raises(LockError, match=r"skills\.lock"):
        read_lock(tmp_path)


def test_chat_5_a_damaged_lock_error_never_repeats_what_the_file_holds(tmp_path: Path) -> None:
    secret = "TOPSECRETVALUE"
    (tmp_path / "skills.lock").write_text(json.dumps({"skills": [good_row(hash=secret)]}))
    with pytest.raises(LockError) as error:
        read_lock(tmp_path)
    assert secret not in str(error.value)
    (tmp_path / "skills.lock").write_text('{"skills": [' + secret)
    with pytest.raises(LockError) as error:
        read_lock(tmp_path)
    assert secret not in str(error.value)


def test_chat_5_a_lock_that_cannot_be_read_is_a_lock_error(tmp_path: Path) -> None:
    (tmp_path / "skills.lock").mkdir()
    with pytest.raises(LockError, match=r"skills\.lock"):
        read_lock(tmp_path)


@settings(max_examples=200, deadline=None)
@given(st.binary(max_size=300) | st.text(max_size=200).map(str.encode))
def test_chat_5_any_file_content_gives_entries_or_a_lock_error(
    tmp_path_factory: pytest.TempPathFactory, content: bytes
) -> None:
    home = tmp_path_factory.mktemp("lock")
    (home / "skills.lock").write_bytes(content)
    try:
        result = read_lock(home)
    except LockError:
        return
    assert all(isinstance(item, LockEntry) for item in result)
