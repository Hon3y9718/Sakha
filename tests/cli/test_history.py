"""Acceptance tests for the history file (docs/PLAN.md, CHT 1 to 5)."""

import json
import stat
import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.history import MAX_CHARS, MAX_ENTRIES, History, history_path
from agentos.core.secrets import Redactor, Secret

KEY = "sk-test-0123456789abcdef0123456789"
NO_SECRETS = Redactor([])


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def fresh(tmp_path: Path, redactor: Redactor = NO_SECRETS) -> History:
    return History(tmp_path / "history" / "h", redactor)


# CHT 1: where it lives


def test_cht_1_a_folder_always_has_the_same_file_and_two_folders_never_share_one(
    tmp_path: Path,
) -> None:
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    assert history_path(tmp_path, one) == history_path(tmp_path, one)
    assert history_path(tmp_path, one) != history_path(tmp_path, two)
    assert history_path(tmp_path, one).parent == tmp_path / "history"
    assert len(history_path(tmp_path, one).name) == 16


def test_cht_1_a_link_to_a_folder_shares_the_folders_history(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real)
    assert history_path(tmp_path, tmp_path / "link") == history_path(tmp_path, real)


# CHT 2, 3: loading and adding


def test_cht_2_a_missing_file_is_an_empty_history(tmp_path: Path) -> None:
    assert fresh(tmp_path).entries == ()


def test_cht_2_a_damaged_line_is_skipped_and_the_rest_still_load(tmp_path: Path) -> None:
    path = tmp_path / "history" / "h"
    path.parent.mkdir()
    path.write_text('"first"\nnot json at all\n42\n"second"\n\n{"a": 1}\n')
    assert History(path, NO_SECRETS).entries == ("first", "second")


def test_cht_3_messages_come_back_in_order_after_a_restart_including_multiple_lines(
    tmp_path: Path,
) -> None:
    history = fresh(tmp_path)
    for text in ("one", "two\nlines\né日", 'three "quoted" \\ back'):
        assert history.add(text) is None
    again = fresh(tmp_path)
    assert again.entries == ("one", "two\nlines\né日", 'three "quoted" \\ back')


@given(st.lists(st.text(max_size=60), max_size=8))
def test_cht_3_whatever_was_added_is_what_comes_back(texts: list[str]) -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        history = History(Path(folder) / "h", NO_SECRETS)
        for text in texts:
            history.add(text)
        expected: list[str] = []
        for text in texts:
            if text.strip() and (not expected or expected[-1] != text):
                expected.append(text)
        assert History(Path(folder) / "h", NO_SECRETS).entries == tuple(expected)


def test_cht_3_blank_text_and_a_repeat_of_the_last_message_are_ignored(tmp_path: Path) -> None:
    history = fresh(tmp_path)
    for text in ("", "   ", "\n\t", "a", "a", "b", "a"):
        history.add(text)
    assert history.entries == ("a", "b", "a")


def test_cht_3_a_known_key_is_redacted_before_it_is_saved(tmp_path: Path) -> None:
    history = fresh(tmp_path, Redactor([Secret(KEY)]))
    history.add(f"my key is {KEY} ok")
    assert KEY not in (tmp_path / "history" / "h").read_text()
    assert KEY not in "".join(fresh(tmp_path).entries)
    assert "my key is" in history.entries[0]


def test_cht_3_a_very_long_message_is_cut_and_only_the_newest_thousand_are_kept(
    tmp_path: Path,
) -> None:
    history = fresh(tmp_path)
    history.add("x" * (MAX_CHARS + 500))
    assert len(history.entries[0]) == MAX_CHARS
    for number in range(MAX_ENTRIES + 5):
        history.add(f"message {number}")
    again = fresh(tmp_path)
    assert len(again.entries) == MAX_ENTRIES
    assert again.entries[-1] == f"message {MAX_ENTRIES + 4}"
    assert again.entries[0] == "message 5"
    assert len((tmp_path / "history" / "h").read_text().splitlines()) == MAX_ENTRIES


# CHT 4: permissions and failures


def test_cht_4_the_folder_is_private_and_so_is_the_file(tmp_path: Path) -> None:
    fresh(tmp_path).add("hello")
    assert mode(tmp_path / "history") == 0o700
    assert mode(tmp_path / "history" / "h") == 0o600


def test_cht_4_a_file_that_cannot_be_written_gives_a_warning_and_the_session_carries_on(
    tmp_path: Path,
) -> None:
    (tmp_path / "history").write_text("this is a file, not a folder")
    history = fresh(tmp_path)
    warning = history.add("hello")
    assert warning is not None
    assert str(tmp_path / "history") in warning
    assert history.entries == ("hello",)  # still there for Up and Down this session
    assert history.previous("") == "hello"


def test_cht_4_the_saved_file_is_one_json_string_per_line(tmp_path: Path) -> None:
    fresh(tmp_path).add("a\nb")
    assert [json.loads(line) for line in (tmp_path / "history" / "h").read_text().splitlines()] == [
        "a\nb"
    ]


# CHT 5: walking


def test_cht_5_up_walks_to_older_messages_and_stops_at_the_oldest(tmp_path: Path) -> None:
    history = fresh(tmp_path)
    for text in ("one", "two", "three"):
        history.add(text)
    assert [history.previous("draft") for _ in range(5)] == [
        "three",
        "two",
        "one",
        "one",
        "one",
    ]


def test_cht_5_down_walks_back_and_ends_with_the_draft_that_was_being_typed(
    tmp_path: Path,
) -> None:
    history = fresh(tmp_path)
    for text in ("one", "two"):
        history.add(text)
    history.previous("my draft")
    history.previous("ignored: already walking")
    assert history.next() == "two"
    assert history.next() == "my draft"
    assert history.next() is None


def test_cht_5_down_with_no_walk_under_way_does_nothing(tmp_path: Path) -> None:
    history = fresh(tmp_path)
    history.add("one")
    assert history.next() is None


def test_cht_5_with_nothing_saved_up_gives_the_draft_back(tmp_path: Path) -> None:
    assert fresh(tmp_path).previous("typing") == "typing"
    assert fresh(tmp_path).next() is None


def test_cht_5_sending_a_message_ends_the_walk(tmp_path: Path) -> None:
    history = fresh(tmp_path)
    history.add("one")
    history.add("two")
    history.previous("x")
    history.previous("x")
    history.add("three")
    assert history.next() is None
    assert history.previous("") == "three"


@pytest.mark.parametrize("count", [1, 2, 7])
def test_cht_5_walking_all_the_way_up_then_down_visits_every_message_once(
    count: int, tmp_path: Path
) -> None:
    history = fresh(tmp_path)
    texts = [f"m{number}" for number in range(count)]
    for text in texts:
        history.add(text)
    up = [history.previous("d") for _ in range(count)]
    assert up == texts[::-1]
    down = [history.next() for _ in range(count)]
    assert down == [*texts[1:], "d"]


def test_cht_4_missing_folders_above_the_history_folder_are_created_too(tmp_path: Path) -> None:
    history = History(tmp_path / "not" / "yet" / "history" / "h", NO_SECRETS)
    assert history.add("hello") is None
    assert History(tmp_path / "not" / "yet" / "history" / "h", NO_SECRETS).entries == ("hello",)


# CHAT 34: searching backwards


def filled(tmp_path: Path, *texts: str) -> History:
    history = fresh(tmp_path)
    for text in texts:
        history.add(text)
    return history


def test_chat_34_a_search_finds_the_newest_match_ignoring_case_then_older_ones(
    tmp_path: Path,
) -> None:
    history = filled(tmp_path, "Deploy one", "other", "deploy two", "nothing")
    first = history.search("DEPLOY")
    assert first == 2
    second = history.search("DEPLOY", before=first)
    assert second == 0
    assert history.search("DEPLOY", before=second) is None


def test_chat_34_no_match_gives_none(tmp_path: Path) -> None:
    assert filled(tmp_path, "a", "b").search("zzz") is None
    assert fresh(tmp_path / "empty").search("a") is None


@given(
    entries=st.lists(st.text(alphabet="abAB ", max_size=6), max_size=12),
    text=st.text(alphabet="abAB", max_size=3),
)
def test_chat_34_every_match_contains_the_text_and_no_newer_match_is_skipped(
    entries: list[str], text: str
) -> None:
    with tempfile.TemporaryDirectory() as folder:
        history = filled(Path(folder), *entries)
    found: list[int] = []
    place = history.search(text)
    while place is not None:
        found.append(place)
        place = history.search(text, before=place)
    shown = history.entries
    assert found == [i for i in reversed(range(len(shown))) if text.lower() in shown[i].lower()]
