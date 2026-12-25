"""Acceptance tests for any casing of commands and options (docs/PLAN.md, CASE 1 to 5)."""

import tempfile
from collections.abc import Callable
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.cli.slash import parse
from agentos.cli.usage import CLI_COMMANDS, matchable_words
from tests.support.terminal import Terminal, configured


def recased(word: str, flips: list[bool]) -> str:
    """`word` with the case of some letters swapped."""
    return "".join(c.swapcase() if flip else c for c, flip in zip(word, flips, strict=False))


def casing(word: str) -> st.SearchStrategy[str]:
    return st.lists(st.booleans(), min_size=len(word), max_size=len(word)).map(
        lambda flips: recased(word, flips)
    )


def outcome(make: Callable[[Path], Terminal], *argv: str) -> tuple[int, list[str], list[str]]:
    with tempfile.TemporaryDirectory() as directory:
        term = make(Path(directory))
        return term.run(*argv), term.out, term.err


COMMAND_NAMES = sorted({c.name for c in CLI_COMMANDS})


def test_case_1_dash_v_prints_the_version_like_the_long_and_capital_forms(tmp_path: Path) -> None:
    results: list[tuple[int, list[str], list[str]]] = []
    for flag in ("--version", "-V", "-v"):
        term = Terminal(tmp_path)
        results.append((term.run(flag), term.out, term.err))
    assert results[0][0] == 0
    assert results[0][1][0].startswith("agentos ")
    assert results[1] == results[0]
    assert results[2] == results[0]


@settings(deadline=None, max_examples=40)
@given(
    word=st.sampled_from(["--version", "-V", "--help", "-h", *COMMAND_NAMES]).flatmap(
        lambda w: st.tuples(st.just(w), casing(w))
    ),
)
def test_case_2_any_casing_of_a_command_word_or_flag_behaves_like_the_exact_one(
    word: tuple[str, str],
) -> None:
    exact, typed = word
    if exact in COMMAND_NAMES:
        assert outcome(Terminal, typed, "-H") == outcome(Terminal, exact, "-h")
    else:
        assert outcome(Terminal, typed) == outcome(Terminal, exact)


@settings(deadline=None, max_examples=30)
@given(typed=st.tuples(casing("tasks"), casing("--limit")))
def test_case_2_option_names_and_subcommand_words_match_in_any_casing(
    typed: tuple[str, str],
) -> None:
    command, option = typed
    assert outcome(Terminal, command, option, "x") == outcome(Terminal, "tasks", "--limit", "x")
    assert outcome(Terminal, "Devices", "LIST") == outcome(Terminal, "devices", "list")


def test_case_2_a_device_is_paired_with_every_word_in_any_casing(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert term.run("Devices", "ADD", "MyPhone", "--KIND", "Device") == 0
    assert term.out[0].startswith("pairing code for MyPhone: ")


@settings(deadline=None, max_examples=20)
@given(text=st.text(alphabet="AbC dEf-HELP", min_size=1, max_size=20).filter(str.strip))
def test_case_3_run_text_reaches_the_task_exactly_as_typed(text: str) -> None:
    if text.strip().lower() in ("-h", "--help") or text == "-":
        return  # help flags show help, and a lone - means "read the text from stdin"
    with tempfile.TemporaryDirectory() as directory:
        term = configured(Path(directory))
        assert term.run("RUN", text) == 0
        assert text in str(term.transport.sent[0].body)


def test_case_3_values_keep_their_case(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert term.run("Devices", "REVOKE", "MyPhone") == 1
    assert "no paired device is named MyPhone" in term.err
    term.err.clear()
    assert term.run("Remote", "ADD", "HTTPS://Example.COM", "extra") == 2
    assert term.run("LOGS", "--TASK", "ABCdef") == 2
    assert "bad value for --task: ABCdef" in "\n".join(term.err)


def test_case_4_a_mistyped_command_in_capitals_is_still_suggested_and_shown_escaped(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path)
    assert term.run("TASKSS") == 2
    assert "did you mean tasks?" in "\n".join(term.err)
    term = Terminal(tmp_path)
    assert term.run("BOGUS\x1b[31m") == 2
    assert "\x1b" not in "\n".join(term.err)
    assert "BOGUS" in "\n".join(term.err)


def test_case_4_a_wrong_option_is_shown_as_typed(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("tasks", "--Bogus") == 2
    assert "unknown option for tasks: --Bogus" in "\n".join(term.err)


def test_case_4_no_two_words_in_the_table_differ_only_by_case() -> None:
    by_lower: dict[str, set[str]] = {}
    for word in matchable_words():
        by_lower.setdefault(word.lower(), set()).add(word)
    assert all(len(spellings) == 1 for spellings in by_lower.values())


@given(command=casing("help"))
def test_case_5_a_slash_command_word_matches_in_any_casing_and_keeps_its_arguments(
    command: str,
) -> None:
    assert parse(f"/{command} Model Name") == ("help", "Model Name")
    assert parse(f"/{command}") == ("help", "")
