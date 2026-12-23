"""Acceptance tests for the catalogue the agent sees (docs/PLAN.md, CHAT 18 and 21)."""

import uuid
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.audit import Actor, AuditEvent
from agentos.core.ids import TaskId, UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.time import Timestamp
from agentos.skills.catalogue import Catalogue, build_catalogue, count_loads
from agentos.skills.checks import CheckedSkill
from agentos.skills.library import FoundSkill, State
from agentos.skills.skill import Skill


def make(
    name: str,
    description: str = "Does a job.",
    *,
    when_to_use: str | None = None,
    state: State = State.ENABLED,
    hidden_from_model: bool = False,
) -> FoundSkill:
    skill = Skill(
        name,
        description,
        when_to_use,
        None,
        (),
        hidden_from_model,
        True,
        None,
        (),
        (),
        "body",
        False,
    )
    return FoundSkill(name, state, Path(name), CheckedSkill(skill, (), "h"), None, None)


def build(
    found: list[FoundSkill],
    *,
    only: tuple[str, ...] = (),
    session: tuple[str, ...] | None = None,
    loads: dict[str, int] | None = None,
    catalogue_chars: int = 4000,
    description_chars: int = 250,
) -> Catalogue:
    return build_catalogue(
        found,
        only=only,
        session=session,
        loads=loads or {},
        catalogue_chars=catalogue_chars,
        description_chars=description_chars,
    )


def listed(catalogue: Catalogue) -> list[str]:
    lines = catalogue.text.split("\n")
    return [line.split(":")[0].removeprefix("- ") for line in lines if line.startswith("- ")]


def test_chat_18_the_catalogue_lists_name_description_and_when_to_use_under_a_heading() -> None:
    found = [make("report", "Writes the weekly report.", when_to_use="When asked for a report.")]
    catalogue = build(found)
    assert "use_skill" in catalogue.text
    assert "installed" in catalogue.text
    assert "- report: Writes the weekly report. When asked for a report." in catalogue.text
    assert catalogue.left_out == 0


def test_chat_18_only_enabled_skills_the_model_may_invoke_are_listed() -> None:
    found = [
        make("a"),
        make("b", state=State.DISABLED),
        make("c", state=State.NEEDS_REVIEW),
        make("d", state=State.HIDDEN),
        make("e", hidden_from_model=True),
    ]
    assert listed(build(found)) == ["a"]


def test_chat_18_only_and_the_session_list_narrow_the_catalogue() -> None:
    found = [make("a"), make("b"), make("c")]
    assert listed(build(found, only=("a", "b"))) == ["a", "b"]
    assert listed(build(found, session=("b", "c"))) == ["b", "c"]
    assert listed(build(found, only=("a", "b"), session=("b", "c"))) == ["b"]
    assert listed(build(found, session=())) == []


def test_chat_18_nothing_to_offer_gives_no_catalogue_at_all() -> None:
    assert build([]) == Catalogue("", 0)
    assert build([make("a", state=State.DISABLED)]) == Catalogue("", 0)


def test_chat_18_each_description_and_when_to_use_is_cut_to_the_limit() -> None:
    found = [make("a", "d" * 100, when_to_use="w" * 100)]
    text = build(found, description_chars=50).text
    assert "d" * 50 in text
    assert "d" * 51 not in text
    assert "w" * 50 in text
    assert "w" * 51 not in text


def test_chat_18_text_is_escaped_so_nothing_hides_in_the_catalogue() -> None:
    found = [make("a", "Does‮ a job\x1b[31m.")]
    text = build(found).text
    assert "‮" not in text
    assert "\x1b" not in text


def test_chat_18_skills_that_do_not_fit_are_left_out_least_loaded_first_and_counted() -> None:
    names = ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"]
    found = [make(name, "x" * 200) for name in names]
    catalogue = build(found, catalogue_chars=800, loads={"j": 9, "i": 5, "h": 5, "a": 1})
    kept = listed(catalogue)
    assert 0 < len(kept) < 10
    assert catalogue.left_out == 10 - len(kept)
    assert f"{catalogue.left_out} " in catalogue.text.rsplit("\n", 1)[-1]
    # most loaded first, ties by name
    priority = ["j", "h", "i", "a", "b", "c", "d", "e", "f", "g"]
    assert set(kept) == set(priority[: len(kept)])


def test_chat_18_the_most_loaded_skill_stays_when_only_one_fits() -> None:
    found = [make("a", "x" * 50), make("z", "x" * 50)]
    one = build(found, loads={"z": 1}, catalogue_chars=len(build(found).text) - 1)
    assert listed(one) == ["z"]


@pytest.mark.parametrize("count", [1, 2, 3, 4, 5])
def test_chat_18_as_many_skills_as_fit_are_kept_and_an_exact_fit_is_kept(count: int) -> None:
    found = [make(name, "x" * 50) for name in "abcde"]
    limit = len(build(found[:count]).text)
    one_less = build(found, catalogue_chars=limit)
    assert len(listed(one_less)) in (count, count - 1)
    assert len(listed(build(found[:count], catalogue_chars=limit))) == count


def test_chat_18_the_kept_skills_are_shown_in_name_order() -> None:
    found = [make("b"), make("a"), make("c")]
    assert listed(build(found, loads={"c": 5})) == ["a", "b", "c"]


def event(kind: str, detail: JsonObject) -> AuditEvent:
    return AuditEvent(
        uuid.uuid7(),
        Timestamp(1),
        UserId.local(),
        TaskId.new(),
        Actor("agent", "main"),
        kind,
        "ok",
        detail,
    )


def test_chat_21_loads_are_counted_from_use_skill_calls_by_name() -> None:
    events = [
        event("tool_called", {"tool": "use_skill", "args": {"name": "a"}}),
        event("tool_called", {"tool": "use_skill", "args": {"name": "a", "file": "x.md"}}),
        event("tool_called", {"tool": "use_skill", "args": {"name": "b"}}),
        event("tool_called", {"tool": "read_file", "args": {"name": "a"}}),
        event("tool_result", {"tool": "use_skill", "args": {"name": "a"}}),
        event("tool_called", {"tool": "use_skill", "args": {"name": 5}}),
        event("tool_called", {"tool": "use_skill", "args": "oops"}),
        event("tool_called", {"tool": "use_skill", "args": {}}),
        event("tool_called", {"tool": "use_skill"}),
        event("tool_called", {"tool": "use_skill", "args": {"name": "b"}}),
    ]
    assert count_loads(events) == {"a": 2, "b": 2}


skill_names = st.from_regex(r"[a-z][a-z0-9]{0,8}", fullmatch=True)
texts_of = st.text(
    st.characters(codec="utf-8", exclude_categories=("Cc", "Cs")), min_size=1, max_size=300
)


@given(
    names=st.lists(skill_names, unique=True, max_size=25),
    texts=st.lists(texts_of, min_size=25, max_size=25),
    states=st.lists(st.sampled_from(list(State)), min_size=25, max_size=25),
    chars=st.integers(500, 3000),
    cut=st.integers(50, 400),
    counts=st.dictionaries(skill_names, st.integers(0, 50)),
)
def test_chat_18_the_catalogue_fits_lists_only_offered_skills_and_counts_what_it_left_out(
    names: list[str],
    texts: list[str],
    states: list[State],
    chars: int,
    cut: int,
    counts: dict[str, int],
) -> None:
    found = [make(n, t, state=s) for n, t, s in zip(names, texts, states, strict=False)]
    catalogue = build(found, loads=counts, catalogue_chars=chars, description_chars=cut)
    eligible = {s.name for s in found if s.state is State.ENABLED}
    kept = listed(catalogue)
    assert len(catalogue.text) <= chars
    assert set(kept) <= eligible
    assert len(kept) + catalogue.left_out == len(eligible)
    assert (catalogue.text == "") == (not kept)
