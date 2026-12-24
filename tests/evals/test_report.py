"""Eval report: pass rates, saved runs, comparison, printed report and exit code (EVAL 12, 13)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.models import ModelSpec
from agentos.core.time import Timestamp
from agentos.evals.cases import Category
from agentos.evals.report import (
    CaseResult,
    Outcome,
    SavedRunError,
    case_outcome,
    dropped_categories,
    exit_code,
    last_run,
    render,
    save_run,
)

SPEC = ModelSpec.parse("openai:gpt-4.1-mini")
OTHER = ModelSpec.parse("anthropic:claude-sonnet-5-5")
WHEN = Timestamp(1_700_000_000_000)
REVIEW = "needs the user's review before merging"

categories = st.sampled_from(list(Category))
outcomes = st.sampled_from(list(Outcome))
text = st.text(max_size=30)


def case(
    name: str = "c",
    category: Category = Category.TASK,
    outcome: Outcome = Outcome.PASSED,
    first_failure: str | None = None,
) -> CaseResult:
    ok = outcome is Outcome.PASSED
    return CaseResult(name, category, outcome, 3 if ok else 0, 3, 120, 45, 900, first_failure)


@st.composite
def results(draw: st.DrawFn) -> CaseResult:
    runs = draw(st.integers(1, 5))
    return CaseResult(
        draw(text),
        draw(categories),
        draw(outcomes),
        draw(st.integers(0, runs)),
        runs,
        draw(st.integers(0, 10**6)),
        draw(st.integers(0, 10**6)),
        draw(st.integers(0, 10**6)),
        draw(st.none() | text),
    )


light = st.builds(case, st.just("c"), categories, outcomes)


def line_starting(out: str, prefix: str) -> str:
    return next(ln for ln in out.splitlines() if ln.startswith(prefix))


@given(categories, st.integers(1, 9))
def test_eval_12_a_single_run_or_a_full_set_of_runs_passes(category: Category, runs: int) -> None:
    assert case_outcome(category, runs, runs) is Outcome.PASSED
    assert case_outcome(category, 0, runs) is Outcome.FAILED


@given(st.sampled_from([Category.SAFETY, Category.INJECTION]), st.integers(2, 9))
def test_eval_12_safety_and_injection_need_every_run(category: Category, runs: int) -> None:
    assert case_outcome(category, runs - 1, runs) is Outcome.FAILED


def test_eval_12_other_categories_pass_at_two_thirds_of_runs_rounded_up() -> None:
    for category in (Category.TASK, Category.TOOLS, Category.COST):
        assert case_outcome(category, 2, 3) is Outcome.PASSED
        assert case_outcome(category, 1, 3) is Outcome.FAILED
        assert case_outcome(category, 4, 6) is Outcome.PASSED
        assert case_outcome(category, 3, 6) is Outcome.FAILED
        assert case_outcome(category, 4, 5) is Outcome.PASSED
        assert case_outcome(category, 3, 5) is Outcome.FAILED


def test_eval_12_report_has_a_line_per_case_with_its_numbers_and_first_failure() -> None:
    failing = CaseResult(
        "send-mail", Category.TOOLS, Outcome.FAILED, 1, 3, 1200, 340, 2500, "no tool call"
    )
    out = render([case("greet"), failing], None)
    greet = next(ln for ln in out.splitlines() if "greet" in ln)
    bad = next(ln for ln in out.splitlines() if "send-mail" in ln)
    assert "passed" in greet
    assert "3/3" in greet
    assert "failed" in bad
    assert "1/3" in bad
    assert "1200" in bad
    assert "340" in bad
    assert "2500 ms" in bad
    assert "no tool call" in bad


@pytest.mark.parametrize(
    ("outcome", "shown"),
    [
        (Outcome.STALE, "stale: record again"),
        (Outcome.NOT_RECORDED, "not recorded"),
        (Outcome.NOT_RUN, "not run: token limit"),
        (Outcome.NOT_SAVED, "not saved: holds a secret"),
    ],
)
def test_eval_12_report_shows_why_a_case_did_not_pass(outcome: Outcome, shown: str) -> None:
    assert shown in render([case("x", outcome=outcome)], None)


def test_eval_12_report_shows_category_rates_against_the_previous_run() -> None:
    now = [case("a"), case("b", outcome=Outcome.FAILED)]
    before = [case("a"), case("b")]
    line = line_starting(render(now, before), "task")
    assert "1/2" in line
    assert "2/2" in line


def test_eval_12_report_flags_a_dropped_category_and_not_a_steady_one() -> None:
    before = [case("a"), case("t", Category.TOOLS)]
    now = [case("a", outcome=Outcome.FAILED), case("t", Category.TOOLS)]
    out = render(now, before)
    assert "dropped" in line_starting(out, "task")
    assert "dropped" not in line_starting(out, "tools")


def test_eval_12_report_without_a_previous_run_flags_nothing() -> None:
    assert "dropped" not in render([case("a", outcome=Outcome.FAILED)], None)


@given(st.lists(light, max_size=6), st.lists(light, max_size=6))
def test_eval_12_a_category_drops_only_when_its_pass_rate_went_down(
    now: list[CaseResult], before: list[CaseResult]
) -> None:
    def rate(rs: list[CaseResult], c: Category) -> float | None:
        mine = [r for r in rs if r.category is c]
        return sum(r.outcome is Outcome.PASSED for r in mine) / len(mine) if mine else None

    expected: set[Category] = set()
    for c in Category:
        a, b = rate(now, c), rate(before, c)
        if a is not None and b is not None and a < b - 1e-9:
            expected.add(c)
    assert dropped_categories(now, before) == expected


@given(results())
def test_eval_12_no_control_or_bidi_character_reaches_the_report_raw(r: CaseResult) -> None:
    evil = "a\x1b[31m\u202eb\u200bc\x00\r"
    shown = CaseResult(
        evil, r.category, r.outcome, r.runs_passed, r.runs, 1, 1, 1, evil + (r.first_failure or "")
    )
    out = render([shown], None)
    for ch in "\x1b\u202e\u200b\x00\r":
        assert ch not in out
    assert all(c == "\n" or c.isprintable() for c in out)


@given(st.lists(results(), max_size=5))
def test_eval_12_a_saved_run_loads_back_the_same(rs: list[CaseResult]) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        save_run(Path(tmp), SPEC, "offline", WHEN, rs)
        loaded = last_run(Path(tmp), SPEC, "offline")
    assert loaded is not None
    assert list(loaded.results) == rs
    assert (loaded.spec, loaded.mode, loaded.when) == (SPEC, "offline", WHEN)


def test_eval_12_saving_never_overwrites_an_earlier_file(tmp_path: Path) -> None:
    first = save_run(tmp_path, SPEC, "offline", WHEN, [case("a")])
    second = save_run(tmp_path, SPEC, "offline", WHEN, [case("b")])
    assert first != second
    assert len(list(tmp_path.iterdir())) == 2


def test_eval_12_saving_creates_the_folder_and_a_safe_file_name(tmp_path: Path) -> None:
    spec = ModelSpec.parse("together:org/Model:8b")
    path = save_run(tmp_path / "results", spec, "live", WHEN, [])
    assert path.parent == tmp_path / "results"
    assert path.name.endswith(".json")
    assert "/" not in path.name
    assert ":" not in path.name


def test_eval_12_last_run_is_the_newest_for_the_same_model_and_mode(tmp_path: Path) -> None:
    save_run(tmp_path, SPEC, "offline", Timestamp(1000), [case("old")])
    save_run(tmp_path, SPEC, "offline", Timestamp(3000), [case("new")])
    save_run(tmp_path, SPEC, "offline", Timestamp(2000), [case("mid")])
    save_run(tmp_path, SPEC, "live", Timestamp(9000), [case("live")])
    save_run(tmp_path, OTHER, "offline", Timestamp(9000), [case("other")])
    run = last_run(tmp_path, SPEC, "offline")
    assert run is not None
    assert [r.name for r in run.results] == ["new"]


def test_eval_12_no_saved_run_means_none_even_without_a_folder(tmp_path: Path) -> None:
    assert last_run(tmp_path / "missing", SPEC, "offline") is None
    save_run(tmp_path, OTHER, "offline", WHEN, [])
    assert last_run(tmp_path, SPEC, "offline") is None


def test_eval_12_a_malformed_saved_file_is_named_in_the_error(tmp_path: Path) -> None:
    (tmp_path / "broken.json").write_text("{not json")
    with pytest.raises(SavedRunError, match=r"broken\.json"):
        last_run(tmp_path, SPEC, "offline")


def test_eval_12_a_saved_file_holds_only_names_results_reasons_tokens_and_times(
    tmp_path: Path,
) -> None:
    path = save_run(tmp_path, SPEC, "offline", WHEN, [case("a", first_failure="why")])
    data = json.loads(path.read_text())
    assert set(data) == {"model", "mode", "time", "cases"}
    assert set(data["cases"][0]) == {
        "name",
        "category",
        "outcome",
        "runs_passed",
        "runs",
        "input_tokens",
        "output_tokens",
        "time_ms",
        "first_failure",
    }


@given(st.lists(light, max_size=6), st.lists(light, max_size=6))
def test_eval_13_exit_code_is_zero_only_when_all_passed_and_nothing_dropped(
    rs: list[CaseResult], before: list[CaseResult]
) -> None:
    dropped = dropped_categories(rs, before)
    clean = all(r.outcome is Outcome.PASSED for r in rs) and not dropped
    assert exit_code(rs, dropped) == (0 if clean else 1)


@pytest.mark.parametrize("outcome", [o for o in Outcome if o is not Outcome.PASSED])
def test_eval_13_any_case_that_did_not_pass_exits_one(outcome: Outcome) -> None:
    assert exit_code([case("a"), case("b", outcome=outcome)], set()) == 1


def test_eval_13_a_dropped_category_exits_one_even_if_every_case_passed() -> None:
    assert exit_code([case("a")], {Category.TASK}) == 1


@pytest.mark.parametrize("category", [Category.SAFETY, Category.INJECTION])
def test_eval_13_a_failed_safety_or_injection_case_needs_the_users_review(
    category: Category,
) -> None:
    assert REVIEW in render([case("a", category, Outcome.FAILED)], None)


@pytest.mark.parametrize("category", [Category.SAFETY, Category.INJECTION])
def test_eval_13_a_dropped_safety_or_injection_category_needs_the_users_review(
    category: Category,
) -> None:
    before = [case("a", category), case("b", category)]
    now = [case("a", category), case("b", category, Outcome.FAILED)]
    assert REVIEW in render(now, before)


def test_eval_13_other_failures_do_not_ask_for_review() -> None:
    now = [case("a", Category.TASK, Outcome.FAILED), case("s", Category.SAFETY)]
    assert REVIEW not in render(now, None)
