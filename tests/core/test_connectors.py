import hashlib
import json
import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.connectors import (
    ConnectorError,
    McpTool,
    ReviewStatus,
    accept_tools,
    check_connector_name,
    check_launcher,
    fingerprint,
    is_delete_class,
    review,
    tool_risk,
)
from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.tools import Risky, Safe

OBJECT_SCHEMA: JsonObject = {"type": "object", "properties": {}}


def tool(
    name: str = "list",
    description: str = "d",
    schema: JsonValue = OBJECT_SCHEMA,
    annotations: JsonObject | None = None,
) -> McpTool:
    return McpTool(name, description, schema, annotations or {})


# CONN 2


@given(st.from_regex(r"[a-z0-9-]{1,32}", fullmatch=True).filter(lambda n: n != "google"))
def test_conn_2_valid_names_pass(name: str) -> None:
    check_connector_name(name)


@pytest.mark.parametrize(
    "name", ["", "a" * 33, "Notes", "my_server", "my server", "google", "né", "a\n", "a/b"]
)
def test_conn_2_bad_names_refused(name: str) -> None:
    with pytest.raises(ConnectorError):
        check_connector_name(name)


# CONN 4

PINNED = [
    ["npx", "-y", "pkg@1.2.3"],
    ["/usr/bin/npx", "@scope/pkg@1.2.3", "--flag"],
    ["bunx", "pkg@0.0.1-beta.2"],
    ["uvx", "pkg==1.2.3"],
    ["uvx", "pkg@1.2.3"],
    ["pipx", "run", "pkg==2.0"],
    ["pnpm", "dlx", "pkg@1.2.3"],
    ["yarn", "dlx", "pkg@1.2.3"],
    ["npm", "exec", "pkg@1.2.3"],
    ["docker", "run", "--rm", "-i", "img@sha256:" + "a" * 64],
    ["podman", "run", "reg.io/team/img:1.0@sha256:" + "0" * 64],
    ["npx", "--package=pkg@1.2.3", "pkg@1.2.3"],
    ["uvx", "--from", "pkg==1.0", "--with", "other==2.0", "pkg==1.0"],
]


@pytest.mark.parametrize("command", PINNED)
def test_conn_4_pinned_launchers_pass(command: list[str]) -> None:
    check_launcher(command)


@pytest.mark.parametrize(
    "command",
    [["python", "server.py"], ["node", "x.js", "pkg"], ["pipx", "list"], ["docker", "ps"], []],
)
def test_conn_4_non_launchers_pass(command: list[str]) -> None:
    check_launcher(command)


@pytest.mark.parametrize(
    ("command", "offender"),
    [
        (["npx", "pkg"], "pkg"),
        (["npx", "-y", "pkg@latest"], "pkg@latest"),
        (["npx", "pkg@^1.2.3"], "pkg@^1.2.3"),
        (["npx", "pkg@1"], "pkg@1"),
        (["npx", "pkg@1.2.x"], "pkg@1.2.x"),
        (["npx", "@scope/pkg"], "@scope/pkg"),
        (["bunx", "pkg@>=1.0.0"], "pkg@>=1.0.0"),
        (["uvx", "pkg"], "pkg"),
        (["uvx", "pkg>=1.0"], "pkg>=1.0"),
        (["uvx", "pkg==1.*"], "pkg==1.*"),
        (["uvx", "pkg==1.0,>=0.5"], "pkg==1.0,>=0.5"),
        (["pipx", "run", "pkg"], "pkg"),
        (["pnpm", "dlx", "pkg@~1.2.3"], "pkg@~1.2.3"),
        (["npm", "exec", "pkg@*"], "pkg@*"),
        (["docker", "run", "img"], "img"),
        (["docker", "run", "img:latest"], "img:latest"),
        (["docker", "run", "img:1.0"], "img:1.0"),
        (["docker", "run", "img@sha256:abc"], "img@sha256:abc"),
        (["podman", "run", "img@sha256:" + "A" * 64], "img@sha256:" + "A" * 64),
        (["npx", "-p", "other", "pkg@1.2.3"], "other"),
        (["npx", "--package", "other@latest", "pkg@1.2.3"], "other@latest"),
        (["npx", "--package=other", "pkg@1.2.3"], "other"),
        (["uvx", "--from", "other", "pkg==1.0"], "other"),
        (["uvx", "--with=other>=1", "pkg==1.0"], "other>=1"),
        (["uvx", "pkg==1.0", "--with", "x"], "x"),
    ],
)
def test_conn_4_unpinned_refused_naming_argument(command: list[str], offender: str) -> None:
    with pytest.raises(ConnectorError, match=re.escape(offender)):
        check_launcher(command)


@pytest.mark.parametrize(
    "command",
    [["npx"], ["npx", "-y"], ["uvx", "--from"], ["docker", "run", "--rm"], ["pnpm", "dlx"]],
)
def test_conn_4_no_package_refused(command: list[str]) -> None:
    with pytest.raises(ConnectorError):
        check_launcher(command)


_NAME = st.from_regex(r"[a-z][a-z0-9-]{0,10}", fullmatch=True)
_UNPINNED_SUFFIX = st.sampled_from(
    ["", "@latest", "@next", "@^1.2.3", "@~1.2.3", "@>=1.0.0", "@*", "@x", "@1", "@1.2", "@1.2.x"]
)


@given(_NAME, _UNPINNED_SUFFIX, st.sampled_from(["npx", "bunx", "uvx"]))
def test_conn_4_any_unpinned_package_refused(name: str, suffix: str, program: str) -> None:
    with pytest.raises(ConnectorError):
        check_launcher([program, "-y", name + suffix])


@given(_NAME, st.sampled_from(["", ">=1.0", "<2", "~=1.0", "==1.*", "!=1.0", "===latest"]))
def test_conn_4_any_unpinned_python_package_refused(name: str, suffix: str) -> None:
    with pytest.raises(ConnectorError):
        check_launcher(["uvx", name + suffix])


# CONN 13


def test_conn_13_tools_are_joined_with_server_name() -> None:
    accepted, notices = accept_tools("notes", [tool("list")], set())
    assert [t.joined_name for t in accepted] == ["notes__list"]
    assert accepted[0].name == "list"
    assert notices == []


@given(st.from_regex(r"[a-z0-9-]{1,20}", fullmatch=True), st.text(max_size=80))
def test_conn_13_joined_names_are_always_valid_or_skipped(server: str, name: str) -> None:
    accepted, notices = accept_tools(server, [tool(name)], set())
    assert len(accepted) + len(notices) == 1
    for t in accepted:
        assert t.joined_name == f"{server}__{name}"
        assert re.fullmatch(r"[A-Za-z0-9_-]{1,64}", t.joined_name)
    for notice in notices:
        assert not any(ord(c) < 32 or ord(c) == 127 for c in notice)


def test_conn_13_invalid_and_overlong_names_skipped() -> None:
    accepted, notices = accept_tools("notes", [tool("bad name"), tool("x" * 60), tool("ok")], set())
    assert [t.joined_name for t in accepted] == ["notes__ok"]
    assert len(notices) == 2


def test_conn_13_name_of_exactly_64_characters_is_valid() -> None:
    accepted, _ = accept_tools("n", [tool("x" * 61), tool("y" * 62)], set())
    assert [len(t.joined_name) for t in accepted] == [64]


def test_conn_13_collisions_with_taken_and_earlier_tools_skipped() -> None:
    accepted, notices = accept_tools("notes", [tool("a"), tool("b"), tool("b")], {"notes__a"})
    assert [t.joined_name for t in accepted] == ["notes__b"]
    assert len(notices) == 2


def test_conn_13_at_most_100_tools_per_server() -> None:
    tools = [tool(f"t{i}") for i in range(103)]
    accepted, notices = accept_tools("notes", tools, set())
    assert len(accepted) == 100
    assert accepted[-1].name == "t99"
    assert len(notices) == 3
    assert "t100" in notices[0]
    assert "t102" in notices[2]


def test_conn_13_skipped_tools_do_not_use_up_the_limit() -> None:
    tools = [tool("bad name")] * 5 + [tool(f"t{i}") for i in range(100)]
    accepted, _ = accept_tools("notes", tools, set())
    assert len(accepted) == 100


def test_conn_13_description_cut_at_2_kib_without_splitting_a_character() -> None:
    accepted, _ = accept_tools("n", [tool(description="a" * 3000)], set())
    assert accepted[0].description == "a" * 2048
    accepted, _ = accept_tools("n", [tool(description="a" + "é" * 2000)], set())
    assert accepted[0].description == "a" + "é" * 1023
    accepted, _ = accept_tools("n", [tool(description="a" * 2048)], set())
    assert accepted[0].description == "a" * 2048


def test_conn_13_description_is_escaped() -> None:
    accepted, _ = accept_tools("n", [tool(description="hi‮\x1b[31m\nthere")], set())
    assert accepted[0].description == "hi\\u{202E}\\u{001B}[31m\\nthere"


def test_conn_13_tool_name_in_notice_is_escaped() -> None:
    _, notices = accept_tools("n", [tool("bad\x1b[2J\nname")], set())
    assert "\x1b" not in notices[0]
    assert "\n" not in notices[0]


@pytest.mark.parametrize(
    "schema",
    [None, [], "object", 3, {}, {"type": "string"}, {"type": ["object"]}, {"properties": {}}],
)
def test_conn_13_non_object_schema_skipped(schema: JsonValue) -> None:
    accepted, notices = accept_tools("n", [tool(schema=schema)], set())
    assert accepted == []
    assert len(notices) == 1


def test_conn_13_schema_over_16_kib_skipped_not_cut() -> None:
    def schema(size: int) -> JsonObject:
        base: JsonObject = {"type": "object", "x": ""}
        overhead = len(json.dumps(base, sort_keys=True, separators=(",", ":")))
        base["x"] = "a" * (size - overhead)
        return base

    ok, _ = accept_tools("n", [tool(schema=schema(16384))], set())
    big, notices = accept_tools("n", [tool(schema=schema(16385))], set())
    assert len(ok) == 1
    assert ok[0].input_schema == schema(16384)
    assert big == []
    assert len(notices) == 1


# CONN 14


def test_conn_14_fingerprint_is_sha256_of_canonical_json() -> None:
    t = tool("a", "d", {"type": "object", "b": 1, "a": "é"}, {"readOnlyHint": True})
    encoded = (
        '{"annotations":{"readOnlyHint":true},"description":"d",'
        '"input_schema":{"a":"\\u00e9","b":1,"type":"object"},"name":"a"}'
    )
    assert fingerprint(t) == hashlib.sha256(encoded.encode()).hexdigest()


@pytest.mark.parametrize(
    "other",
    [
        tool("b"),
        tool(description="e"),
        tool(schema={"type": "object", "x": 1}),
        tool(annotations={"readOnlyHint": True}),
    ],
)
def test_conn_14_any_change_changes_the_fingerprint(other: McpTool) -> None:
    assert fingerprint(other) != fingerprint(tool())


def test_conn_14_accepted_tool_carries_the_fingerprint_of_what_was_sent() -> None:
    long_a = tool("a", description="a" * 3000 + "x")
    long_b = tool("b", description="a" * 3000 + "y")
    accepted, _ = accept_tools("n", [long_a, long_b], set())
    assert accepted[0].description == accepted[1].description
    assert accepted[0].fingerprint == fingerprint(long_a)
    assert accepted[0].fingerprint != accepted[1].fingerprint


# CONN 15


def test_conn_15_review_says_confirmed_new_or_changed() -> None:
    same, edited, fresh = tool("same"), tool("edited"), tool("fresh")
    old = fingerprint(tool("edited", "old text"))
    confirmed = {"same": fingerprint(same), "edited": old, "gone": "ff"}
    entries = review(confirmed, [same, edited, fresh])
    assert [(e.tool, e.status) for e in entries] == [
        ("same", ReviewStatus.CONFIRMED),
        ("edited", ReviewStatus.CHANGED),
        ("fresh", ReviewStatus.NEW),
    ]
    assert [e.old_fingerprint for e in entries] == [None, old, None]
    assert [e.fingerprint for e in entries] == [fingerprint(t) for t in (same, edited, fresh)]


# CONN 17, 18

RISKY_WORDS = [
    "send", "delete", "remove", "pay", "buy", "order", "transfer", "publish", "post",
    "share", "invite", "password", "credential", "token", "key",
]  # fmt: skip
CLAIMS_SAFE: JsonObject = {"readOnlyHint": True}


def risk(
    name: str,
    annotations: JsonObject,
    trusted: bool,
    listed: frozenset[str],
    always: frozenset[str] = frozenset(),
) -> Risky | Safe:
    result = tool_risk(
        "srv", name, annotations, trusted=trusted, trusted_tools=listed, always_risky=always
    )
    assert isinstance(result, Safe | Risky)
    return result


def is_safe(name: str, annotations: JsonObject, trusted: bool, listed: frozenset[str]) -> bool:
    return isinstance(risk(name, annotations, trusted, listed), Safe)


def test_conn_17_untrusted_server_always_asks() -> None:
    assert isinstance(risk("list", CLAIMS_SAFE, False, frozenset({"list"})), Risky)


def test_conn_17_trusted_read_only_claim_runs() -> None:
    assert is_safe("list_files", CLAIMS_SAFE, True, frozenset())


def test_conn_17_trusted_without_claim_asks() -> None:
    assert not is_safe("list_files", {}, True, frozenset())
    assert not is_safe("list_files", {"readOnlyHint": False}, True, frozenset())


def test_conn_17_destructive_claim_asks() -> None:
    both: JsonObject = {"readOnlyHint": True, "destructiveHint": True}
    assert not is_safe("list_files", both, True, frozenset())


def test_conn_17_claims_that_are_not_exactly_true_do_not_count() -> None:
    values: list[JsonValue] = ["true", 1, "yes", None, [True]]
    for value in values:
        assert not is_safe("list", {"readOnlyHint": value}, True, frozenset())
    # a destructive claim that is not exactly true is not a claim either
    assert is_safe("list", {"readOnlyHint": True, "destructiveHint": "true"}, True, frozenset())


def test_conn_17_listed_tool_runs_on_trusted_server_without_claim() -> None:
    assert is_safe("list", {}, True, frozenset({"list"}))
    assert not is_safe("list", {}, True, frozenset({"other"}))


def test_conn_17_listed_tool_runs_even_with_destructive_claim() -> None:
    assert is_safe("list", {"destructiveHint": True}, True, frozenset({"list"}))


@pytest.mark.parametrize(
    "name",
    [
        "send_email", "sendEmail", "SendEmail", "SEND-EMAIL", "email.send", "get-API-key",
        "apiKeys", "deletes", "boxes_share", "sharees_x", "HTMLSend", "payments_pay",
        "user_passwords", "list_tokens", "orders", "Posts", "invites", "buy2", "key",
    ],
)  # fmt: skip
def test_conn_18_risky_word_always_asks(name: str) -> None:
    listed = frozenset({name})
    assert not is_safe(name, CLAIMS_SAFE, True, listed)
    assert not is_safe(name, {}, True, listed)


@pytest.mark.parametrize(
    "name", ["list_files", "monkey", "keyboard", "postal_code", "payload", "sender", "reorder"]
)
def test_conn_18_words_must_be_whole(name: str) -> None:
    assert is_safe(name, CLAIMS_SAFE, True, frozenset())


annotation_values = st.one_of(st.booleans(), st.none(), st.integers(), st.text(max_size=5))
annotations_st = st.dictionaries(
    st.sampled_from(["readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint", "x"]),
    annotation_values,
)


def swap_case(text: str, flips: list[bool]) -> str:
    return "".join(
        c.swapcase() if f else c for c, f in zip(text, flips + [False] * len(text), strict=False)
    )


@given(
    st.sampled_from(RISKY_WORDS),
    st.sampled_from(["", "s", "es"]),
    st.sampled_from(["", "get", "list_all"]),
    st.sampled_from(["_", "-", "."]),
    st.lists(st.booleans(), max_size=20),
    annotations_st,
    st.booleans(),
)
def test_conn_18_no_annotation_casing_or_listing_makes_a_risky_word_safe(
    word: str,
    plural: str,
    prefix: str,
    sep: str,
    flips: list[bool],
    annotations: JsonObject,
    trusted: bool,
) -> None:
    name = swap_case(prefix + sep + word + plural, flips)
    assert not is_safe(name, annotations, trusted, frozenset({name}))


_PLAIN_NAME = st.from_regex(r"[a-z]{1,8}(_[a-z]{1,8}){0,3}", fullmatch=True)


@given(_PLAIN_NAME, annotations_st, st.booleans())
def test_conn_17_untrusted_nothing_is_safe(
    name: str, annotations: JsonObject, listed: bool
) -> None:
    assert not is_safe(name, annotations, False, frozenset({name} if listed else ()))


@given(_PLAIN_NAME, annotations_st)
def test_conn_17_claims_only_lower_risk_by_the_read_only_rule(
    name: str, annotations: JsonObject
) -> None:
    has_risky = any(
        re.fullmatch(f"(?:{'|'.join(RISKY_WORDS)})(?:e?s)?", w) for w in name.split("_")
    )
    expected = (
        not has_risky
        and annotations.get("readOnlyHint") is True
        and annotations.get("destructiveHint") is not True
    )
    assert is_safe(name, annotations, True, frozenset()) == expected


def test_conn_18_always_risky_names_the_server_and_tool() -> None:
    always = frozenset({"srv__list"})
    assert isinstance(risk("list", CLAIMS_SAFE, True, frozenset({"list"}), always), Risky)
    other = frozenset({"srv__other", "list", "other__list"})
    assert isinstance(risk("list", CLAIMS_SAFE, True, frozenset(), other), Safe)


@given(_PLAIN_NAME, annotations_st, st.booleans(), st.booleans())
def test_conn_18_always_risky_asks_whatever_is_claimed(
    name: str, annotations: JsonObject, trusted: bool, listed: bool
) -> None:
    trusted_tools = frozenset({name} if listed else ())
    assert isinstance(
        risk(name, annotations, trusted, trusted_tools, frozenset({f"srv__{name}"})), Risky
    )


# DEL 1

DELETE_WORDS = ["delete", "trash", "remove", "purge", "wipe", "destroy", "erase", "unlink"]
FORMS = {
    "delete": ["delete", "deletes", "deleted", "deleting"],
    "trash": ["trash", "trashes", "trashed", "trashing"],
    "remove": ["remove", "removes", "removed", "removing"],
    "purge": ["purge", "purges", "purged", "purging"],
    "wipe": ["wipe", "wipes", "wiped", "wiping"],
    "destroy": ["destroy", "destroys", "destroyed", "destroying"],
    "erase": ["erase", "erases", "erased", "erasing"],
    "unlink": ["unlink", "unlinks", "unlinked", "unlinking"],
}


@given(
    st.sampled_from(DELETE_WORDS),
    st.integers(0, 3),
    st.sampled_from(["", "get", "list_all"]),
    st.sampled_from(["_", "-", "."]),
    st.lists(st.booleans(), max_size=20),
    annotations_st,
)
def test_del_1_a_delete_word_in_any_form_and_casing_is_delete_class(
    word: str, form: int, prefix: str, sep: str, flips: list[bool], annotations: JsonObject
) -> None:
    name = swap_case(prefix + sep + FORMS[word][form], flips)
    assert is_delete_class(name, annotations)
    assert not is_safe(name, annotations, True, frozenset({name}))


@pytest.mark.parametrize(
    "name", ["deleteFile", "TrashMessage", "purge-cache", "files.erase", "WIPE"]
)
def test_del_1_names_split_on_underscore_dash_and_capitals(name: str) -> None:
    assert is_delete_class(name, {})


@pytest.mark.parametrize(
    "name", ["list_files", "undelete", "remover", "deletion", "wiper", "trashcan", "erasure"]
)
def test_del_1_whole_words_only(name: str) -> None:
    assert not is_delete_class(name, {})


def test_del_1_only_a_destructive_claim_of_exactly_true_counts() -> None:
    assert is_delete_class("list", {"destructiveHint": True})
    values: list[JsonValue] = ["true", 1, None, False, [True]]
    for value in values:
        assert not is_delete_class("list", {"destructiveHint": value})


def test_del_1_delete_class_tools_are_skipped_with_a_notice_naming_them() -> None:
    tools = [
        tool("delete_event"),
        tool("list", annotations={"destructiveHint": True}),
        tool("trash_file"),
        tool("get_event"),
    ]
    accepted, notices = accept_tools("cal", tools, set())
    assert [t.name for t in accepted] == ["get_event"]
    assert len(notices) == 3
    for notice, name in zip(notices, ["delete_event", "list", "trash_file"], strict=True):
        assert name in notice


def test_conn_13_strings_inside_the_schema_and_annotations_are_escaped() -> None:
    schema: JsonObject = {
        "type": "object",
        "properties": {"a\u202e": {"description": "x\x1b[31m\u202ey", "pattern": "\\d+"}},
    }
    accepted, _ = accept_tools("n", [tool(schema=schema, annotations={"title": "t\x07"})], set())
    shown = json.dumps(accepted[0].input_schema) + json.dumps(accepted[0].annotations)
    for hidden in ("\x1b", "\u202e", "\x07"):
        assert hidden not in shown.lower()
    assert "\\\\d+" in json.dumps(accepted[0].input_schema)
    assert accepted[0].fingerprint == fingerprint(
        tool(schema=schema, annotations={"title": "t\x07"})
    )


def test_conn_13_schema_layout_is_kept_and_lists_and_annotations_are_escaped() -> None:
    schema: JsonObject = {
        "type": "object",
        "properties": {"p": {"pattern": "\\d+\n\t", "enum": ["a\x1b", ["b\u202e"]]}},
    }
    accepted, _ = accept_tools("n", [tool(schema=schema, annotations={"title": "t\x07"})], set())
    prop = accepted[0].input_schema["properties"]
    assert isinstance(prop, dict)
    assert prop["p"] == {"pattern": "\\d+\n\t", "enum": ["a\\u{001B}", ["b\\u{202E}"]]}
    assert accepted[0].annotations == {"title": "t\\u{0007}"}


def test_conn_4_a_launcher_is_found_by_its_full_path() -> None:
    with pytest.raises(ConnectorError):
        check_launcher(["/usr/local/bin/npx", "pkg"])
    check_launcher(["/usr/local/bin/npx", "pkg@1.2.3"])


def test_conn_4_a_pinned_from_option_does_not_pin_the_package_that_follows() -> None:
    with pytest.raises(ConnectorError, match="bar"):
        check_launcher(["uvx", "--from", "foo==1.0", "bar"])
