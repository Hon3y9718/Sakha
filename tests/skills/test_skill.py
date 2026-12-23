"""Acceptance tests for reading a SKILL.md (docs/PLAN.md, CHAT 1 and 2)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.skills.skill import Skill, SkillError, parse_skill

MINIMAL = "---\nname: report\ndescription: Write the weekly report.\n---\nDo the thing.\n"


def doc(header: str, body: str = "Body.\n") -> str:
    return f"---\n{header}\n---\n{body}"


# CHAT 1


def test_chat_1_a_minimal_skill_gives_its_name_description_and_body() -> None:
    skill = parse_skill(MINIMAL, "report")
    assert (skill.name, skill.description, skill.body) == (
        "report",
        "Write the weekly report.",
        "Do the thing.\n",
    )
    assert skill.when_to_use is None
    assert skill.argument_hint is None
    assert skill.arguments == ()
    assert skill.allowed_tools == ()
    assert skill.disable_model_invocation is False
    assert skill.user_invocable is True


def test_chat_1_windows_line_ends_work_and_the_body_keeps_its_own_text() -> None:
    text = "---\r\nname: report\r\ndescription: Hi\r\n---\r\nline one\r\n\r\n---\r\nline two\r\n"
    assert parse_skill(text, "report").body == "line one\r\n\r\n---\r\nline two\r\n"


def test_chat_1_the_header_may_be_exactly_16_kib_and_no_more() -> None:
    start = "name: report\ndescription: Hi\n"
    header = start + "#" + "x" * (16 * 1024 - len(start) - 2) + "\n"
    assert len(header.encode()) == 16 * 1024
    assert parse_skill(f"---\n{header}---\nb", "report").name == "report"
    with pytest.raises(SkillError, match="header"):
        parse_skill(f"---\n{header}#\n---\nb", "report")


@pytest.mark.parametrize(
    ("text", "field"),
    [
        ("name: report\n---\nbody", "header"),  # no opening line
        ("---\nname: report\ndescription: Hi\nbody", "header"),  # no closing line
        ("---\n- a\n- b\n---\nbody", "header"),  # a list, not a mapping
        ("---\njust text\n---\nbody", "header"),
        ("---\nname: [unclosed\n---\nbody", "header"),
        ("---\n---\nbody", "header"),
        ("---\nd: 2020-13-45\n---\nb", "header"),
        ("---\n" + "[" * 5000 + "\n---\nbody", "header"),
        ("---\ndescription: Hi\n---\nb", "name"),
        ("---\nname: report\n---\nb", "description"),
    ],
)
def test_chat_1_a_broken_document_is_a_skill_error_naming_the_field(text: str, field: str) -> None:
    with pytest.raises(SkillError, match=field):
        parse_skill(text, "report")


@pytest.mark.parametrize(
    "name",
    [
        "Report",
        "-report",
        "report-",
        "re--port",
        "re port",
        "re_port",
        "repört",
        "a" * 65,
        "",
        "report\\n",
        "other",
        "OTHERSECRET",
    ],
)
def test_chat_1_a_bad_or_mismatched_name_is_refused_without_repeating_it(name: str) -> None:
    text = doc(f'name: "{name}"\ndescription: Hi')
    with pytest.raises(SkillError, match="name") as error:
        parse_skill(text, "report")
    assert name == "" or name not in str(error.value)


@pytest.mark.parametrize("name", ["report", "a", "a-b-c", "a1", "1a", "9", "x" * 64])
def test_chat_1_good_names_are_accepted(name: str) -> None:
    assert parse_skill(doc(f"name: '{name}'\ndescription: Hi"), name).name == name


@pytest.mark.parametrize("value", ["", "x" * 1025])
def test_chat_1_a_description_must_be_1_to_1024_characters(value: str) -> None:
    with pytest.raises(SkillError, match="description"):
        parse_skill(doc(f"name: report\ndescription: '{value}'"), "report")


@pytest.mark.parametrize("length", [1, 1024])
def test_chat_1_a_description_of_1_or_1024_characters_is_accepted(length: int) -> None:
    skill = parse_skill(doc(f"name: report\ndescription: '{'x' * length}'"), "report")
    assert len(skill.description) == length


@pytest.mark.parametrize("field", ["description", "when_to_use", "argument-hint"])
@pytest.mark.parametrize(
    "char",
    ["\\a", "\\e", "\\u202e", "\\u200b", "\\ufeff", "\\u2028", "\\x85", "\\u00a0", "\\r", "\\t"],
)
def test_chat_1_control_and_hiding_characters_are_refused_and_never_repeated(
    field: str, char: str
) -> None:
    header = f'name: report\ndescription: Hi\n{field}: "ab{char}SECRETcd"'
    with pytest.raises(SkillError, match=field) as error:
        parse_skill(doc(header), "report")
    assert "SECRET" not in str(error.value)


def test_chat_1_a_line_break_inside_a_description_is_refused_but_a_final_one_is_not() -> None:
    folded = "name: report\ndescription: |\n  one\n  two"
    with pytest.raises(SkillError, match="description"):
        parse_skill(doc(folded), "report")
    final = parse_skill(doc("name: report\ndescription: |\n  one"), "report")
    assert final.description == "one"


@pytest.mark.parametrize(
    "line",
    [
        'license: "MIT\\u202e"',
        'license: "M\\u0007IT"',
        'metadata: {"a\\u202e": b}',
        'metadata: {a: "b\\u0007"}',
        'metadata: {a: "b\\nc"}',
    ],
)
def test_chat_1_license_and_metadata_refuse_control_and_hiding_characters(line: str) -> None:
    with pytest.raises(SkillError, match=line.split(":")[0]):
        parse_skill(doc(f"name: report\ndescription: Hi\n{line}"), "report")


@pytest.mark.parametrize("value", ["MAX", "two spaces  "])
def test_chat_1_a_description_keeps_its_text_but_for_a_final_line_end(value: str) -> None:
    text = doc(f'name: report\ndescription: "{value}"')
    assert parse_skill(text, "report").description == value


def test_chat_1_a_name_over_64_characters_is_refused_even_when_it_is_the_folder_name() -> None:
    name = "x" * 65
    with pytest.raises(SkillError, match="name"):
        parse_skill(doc(f"name: {name}\ndescription: Hi"), name)


@pytest.mark.parametrize(
    "extra",
    [
        "when_to_use: 5",
        "argument-hint: [a]",
        "user-invocable: 'no'",
        "disable-model-invocation: 1",
        "license: [MIT]",
        "metadata: [a]",
        "metadata: {a: [b]}",
        "arguments: 5",
        "arguments: [1]",
        "allowed-tools: 5",
        "allowed-tools: [[a]]",
    ],
)
def test_chat_1_a_field_of_the_wrong_kind_is_a_skill_error_naming_it(extra: str) -> None:
    with pytest.raises(SkillError, match=extra.split(":")[0]):
        parse_skill(doc(f"name: report\ndescription: Hi\n{extra}"), "report")


@pytest.mark.parametrize("header", ["name: 5\ndescription: Hi", "name: report\ndescription: [a]"])
def test_chat_1_a_name_or_description_that_is_not_text_is_a_skill_error(header: str) -> None:
    with pytest.raises(SkillError):
        parse_skill(doc(header), "report")


_PIECES = st.sampled_from(
    [
        *("---", "\n", ": ", "name", "report", "description", "- ", "[", "]", "{", "}", "&a"),
        *("*a", "!!str", "!!python/object:os.system", "'", '"', "#", "|", ">", "\r", "\u202e"),
        *("\x00", " ", "metadata", "arguments", "allowed-tools", "user-invocable", "true"),
        *("2020-13-45", "? "),
    ]
)


@given(st.lists(_PIECES, max_size=40).map("".join) | st.text(max_size=300))
def test_chat_1_any_text_gives_a_skill_or_a_skill_error(text: str) -> None:
    for candidate in (text, f"---\n{text}", f"---\n{text}\n---\nbody"):
        try:
            result = parse_skill(candidate, "report")
        except SkillError:
            continue
        assert isinstance(result, Skill)
        assert result.name == "report"


# CHAT 2


def test_chat_2_every_used_field_is_read() -> None:
    header = """\
name: report
description: Write it
when_to_use: On Fridays
argument-hint: "[week]"
arguments: week format
disable-model-invocation: true
user-invocable: false
license: MIT
allowed-tools: shell read_file
metadata:
  author: me
  version: "2"
"""
    skill = parse_skill(doc(header), "report")
    assert skill.when_to_use == "On Fridays"
    assert skill.argument_hint == "[week]"
    assert skill.arguments == ("week", "format")
    assert skill.disable_model_invocation is True
    assert skill.user_invocable is False
    assert skill.license == "MIT"
    assert skill.allowed_tools == ("shell", "read_file")
    assert skill.metadata == (("author", "me"), ("version", "2"))


def test_chat_2_arguments_and_allowed_tools_may_also_be_lists() -> None:
    header = "name: report\ndescription: Hi\narguments: [a, b]\nallowed-tools: [shell, 'x y']"
    skill = parse_skill(doc(header), "report")
    assert skill.arguments == ("a", "b")
    assert skill.allowed_tools == ("shell", "x y")


def test_chat_2_other_fields_are_ignored_whatever_they_hold() -> None:
    header = (
        "name: report\ndescription: Hi\nhooks: {a: [1]}\nmodel: x\neffort: [high]\n"
        "paths: 5\ncontext: fork\ndisallowed-tools: [shell]\nunknown: {a: b}"
    )
    skill = parse_skill(doc(header), "report")
    assert skill == parse_skill(doc("name: report\ndescription: Hi"), "report")


def test_chat_2_a_command_in_the_body_stays_text_and_is_noted() -> None:
    body = "Run !`rm -rf /` now\n"
    skill = parse_skill(doc("name: report\ndescription: Hi", body), "report")
    assert skill.body == body
    assert skill.runs_commands is True
    assert parse_skill(MINIMAL, "report").runs_commands is False
    plain = parse_skill(doc("name: report\ndescription: Hi", "Wow! `code` ok\n"), "report")
    assert plain.runs_commands is False


def test_chat_2_a_header_that_would_run_code_is_refused() -> None:
    header = "name: report\ndescription: !!python/object/apply:builtins.len [[1]]"
    with pytest.raises(SkillError):
        parse_skill(doc(header), "report")
