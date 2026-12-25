"""Rules for questions an MCP server may ask (PLAN.md, ELI 3, 4, 5)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.elicitation import (
    CUT_MARKER,
    ElicitationAnswerError,
    FormQuestion,
    QuestionRefused,
    UrlQuestion,
    answer_result,
    question_key,
    read_question,
)
from agentos.core.jsonvalue import JsonObject, JsonValue


def form(schema: JsonValue, message: JsonValue = "Pick one") -> JsonObject:
    return {"mode": "form", "message": message, "requestedSchema": schema}


def choice_schema(*choices: JsonValue, name: str = "pick") -> JsonObject:
    return {
        "type": "object",
        "properties": {name: {"type": "string", "enum": list(choices)}},
        "required": [name],
    }


def with_required(required: JsonValue) -> JsonObject:
    return {**choice_schema("x"), "required": required}


def url_q(url: JsonValue, message: JsonValue = "Sign in") -> JsonObject:
    return {"mode": "url", "message": message, "url": url, "elicitationId": "e-1"}


def test_eli_3_no_field_form_is_accepted() -> None:
    q = read_question(form({"type": "object", "properties": {}}))
    assert q == FormQuestion("Pick one")


def test_eli_3_mode_may_be_left_out_for_a_form() -> None:
    params = form({"type": "object"})
    del params["mode"]
    assert read_question(params) == FormQuestion("Pick one")


def test_eli_3_one_choice_field_is_accepted() -> None:
    q = read_question(form(choice_schema("a", "b")))
    assert q == FormQuestion("Pick one", "pick", ("a", "b"))


def test_eli_3_twenty_choices_ok_twenty_one_refused() -> None:
    assert isinstance(read_question(form(choice_schema(*map(str, range(20))))), FormQuestion)
    assert isinstance(read_question(form(choice_schema(*map(str, range(21))))), QuestionRefused)


def test_eli_3_choice_length_boundary() -> None:
    assert isinstance(read_question(form(choice_schema("x" * 200))), FormQuestion)
    assert isinstance(read_question(form(choice_schema("x" * 201))), QuestionRefused)


def test_eli_3_empty_name_refused_and_long_name_boundary() -> None:
    assert isinstance(read_question(form(choice_schema("a", name="n" * 200))), FormQuestion)
    assert isinstance(read_question(form(choice_schema("a", name="n" * 201))), QuestionRefused)
    assert isinstance(read_question(form(choice_schema("a", name=""))), QuestionRefused)


REFUSED_FORMS: list[JsonValue] = [
    "text",
    None,
    {"type": "array"},
    {"type": "object", "title": "x"},
    {"type": "object", "properties": {"a": {"type": "string"}}},
    {"type": "object", "properties": {"a": {"type": "string", "enum": ["x"], "title": "t"}}},
    {"type": "object", "properties": {"a": {"type": "string", "enum": ["x"], "default": "x"}}},
    {"type": "object", "properties": {"a": {"type": "string", "enum": ["x"], "format": "email"}}},
    {"type": "object", "properties": {"a": {"type": "number", "enum": [1]}}},
    {"type": "object", "properties": {"a": {"type": "boolean"}}},
    {"type": "object", "properties": {"a": {"type": "string", "enum": []}}},
    {"type": "object", "properties": {"a": {"type": "string", "enum": ["x", "x"]}}},
    {"type": "object", "properties": {"a": {"type": "string", "enum": ["x", 1]}}},
    {"type": "object", "properties": {"a": {"type": "string", "enum": "xy"}}},
    {"type": "object", "properties": {"a": "x"}},
    {"type": "object", "properties": ["a"]},
    with_required(["other"]),
    with_required("pick"),
    with_required([["pick"]]),
    {
        "type": "object",
        "properties": {
            "a": {"type": "string", "enum": ["x"]},
            "b": {"type": "string", "enum": ["y"]},
        },
    },
]


@pytest.mark.parametrize("schema", REFUSED_FORMS)
def test_eli_3_other_forms_are_refused(schema: JsonValue) -> None:
    assert isinstance(read_question(form(schema)), QuestionRefused)


def test_eli_3_schema_missing_or_params_not_an_object_refused() -> None:
    assert isinstance(read_question({"mode": "form", "message": "m"}), QuestionRefused)
    assert isinstance(read_question(["x"]), QuestionRefused)
    assert isinstance(read_question(None), QuestionRefused)


@pytest.mark.parametrize("message", [None, 5, ""])
def test_eli_3_message_is_required(message: JsonValue) -> None:
    assert isinstance(read_question(form({"type": "object"}, message)), QuestionRefused)


def test_eli_3_unknown_mode_refused() -> None:
    assert isinstance(read_question(form({"type": "object"}) | {"mode": "other"}), QuestionRefused)


def test_eli_3_message_is_escaped_for_display() -> None:
    q = read_question(form({"type": "object"}, "a\u202eb\nc"))
    assert q == FormQuestion("a\\u{202E}b\\nc")


def test_eli_3_long_message_is_cut_with_a_marker() -> None:
    q = read_question(form({"type": "object"}, "x" * 3000))
    assert isinstance(q, FormQuestion)
    assert q.message == "x" * 2048 + CUT_MARKER
    exact = read_question(form({"type": "object"}, "x" * 2048))
    assert exact == FormQuestion("x" * 2048)


def test_eli_3_cut_never_splits_a_character() -> None:
    q = read_question(form({"type": "object"}, "\u00e9" * 2000))
    assert isinstance(q, FormQuestion)
    assert q.message == "\u00e9" * 1024 + CUT_MARKER
    odd = read_question(form({"type": "object"}, "a" + "\u00e9" * 1500))
    assert isinstance(odd, FormQuestion)
    assert odd.message == "a" + "\u00e9" * 1023 + CUT_MARKER


json_leaves = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.text(max_size=10),
)
json_values: st.SearchStrategy[JsonValue] = st.recursive(
    json_leaves,
    lambda inner: st.one_of(
        st.lists(inner, max_size=3), st.dictionaries(st.text(max_size=6), inner, max_size=3)
    ),
    max_leaves=12,
)
keys = st.sampled_from(["type", "properties", "required", "enum", "title", "a", "default"])
near_schemas: st.SearchStrategy[JsonValue] = st.recursive(
    st.one_of(json_leaves, st.sampled_from(["object", "string"])),
    lambda inner: st.one_of(st.lists(inner, max_size=3), st.dictionaries(keys, inner, max_size=4)),
    max_leaves=15,
)


def is_allowed_shape(schema: JsonValue) -> bool:
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return False
    if not set(schema) <= {"type", "properties", "required"}:
        return False
    props = schema.get("properties", {})
    if not isinstance(props, dict) or len(props) > 1:
        return False
    for prop in props.values():
        if not isinstance(prop, dict) or set(prop) != {"type", "enum"}:
            return False
        enum = prop["enum"]
        if prop["type"] != "string" or not isinstance(enum, list):
            return False
        if not 1 <= len(enum) <= 20:
            return False
        if not all(isinstance(c, str) and len(c) <= 200 for c in enum):
            return False
        if len(set(map(str, enum))) != len(enum):
            return False
    return True


@given(schema=st.one_of(json_values, near_schemas))
def test_eli_3_nothing_outside_the_shape_is_accepted(schema: JsonValue) -> None:
    result = read_question(form(schema))
    if isinstance(result, FormQuestion):
        assert is_allowed_shape(schema)


def test_eli_4_https_address_accepted_with_host() -> None:
    q = read_question(url_q("https://Example.com:8443/a?b=c#d"))
    assert q == UrlQuestion("Sign in", "https://Example.com:8443/a?b=c#d", "example.com", "e-1")


def test_eli_4_http_accepted() -> None:
    assert isinstance(read_question(url_q("http://example.com")), UrlQuestion)


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "ftp://example.com/",
        "file:///etc/passwd",
        "example.com/path",
        "https:///path",
        "https://",
        "https://user@example.com/",
        "https://user:pw@example.com/",
        "https://example.com/\u202e",
        "https://example.com/\n",
        "https://example.com/a b",
        "https://example.com\\evil.test",
        "https://example.com:99999/",
        "https://example.com:abc/",
        "",
    ],
)
def test_eli_4_other_addresses_refused(url: str) -> None:
    assert isinstance(read_question(url_q(url)), QuestionRefused)


def test_eli_4_address_length_boundary() -> None:
    base = "https://example.com/"
    assert isinstance(read_question(url_q(base + "a" * (2048 - len(base)))), UrlQuestion)
    assert isinstance(read_question(url_q(base + "a" * (2049 - len(base)))), QuestionRefused)


def test_eli_4_url_question_needs_address_and_id() -> None:
    assert isinstance(
        read_question({"mode": "url", "message": "m", "url": "https://a.b"}), QuestionRefused
    )
    assert isinstance(
        read_question({"mode": "url", "message": "m", "elicitationId": "e"}), QuestionRefused
    )
    assert isinstance(read_question(url_q(5)), QuestionRefused)
    bad_id = url_q("https://a.b") | {"elicitationId": "e\n1"}
    assert isinstance(read_question(bad_id), QuestionRefused)
    no_id = url_q("https://a.b") | {"elicitationId": ""}
    assert isinstance(read_question(no_id), QuestionRefused)
    long_id = url_q("https://a.b") | {"elicitationId": "e" * 201}
    assert isinstance(read_question(long_id), QuestionRefused)
    assert isinstance(
        read_question(url_q("https://a.b") | {"elicitationId": "e" * 200}), UrlQuestion
    )


def test_eli_4_url_message_is_escaped_and_required() -> None:
    q = read_question(url_q("https://a.b", "x\u202ey"))
    assert isinstance(q, UrlQuestion)
    assert q.message == "x\\u{202E}y"
    assert isinstance(read_question(url_q("https://a.b", None)), QuestionRefused)


@given(url=st.text(max_size=60))
def test_eli_4_only_plain_http_addresses_are_accepted(url: str) -> None:
    q = read_question(url_q(url))
    if isinstance(q, UrlQuestion):
        assert url.startswith(("http://", "https://"))
        assert q.url == url
        assert q.host
        assert "@" not in url
        assert all(c.isprintable() and c not in " \\" for c in url)


@given(
    host=st.from_regex(r"[a-z]{1,10}(\.[a-z]{1,10}){0,2}", fullmatch=True),
    path=st.from_regex(r"(/[a-z0-9]{0,8}){0,3}", fullmatch=True),
)
def test_eli_4_ordinary_addresses_are_accepted(host: str, path: str) -> None:
    q = read_question(url_q(f"https://{host}{path}"))
    assert isinstance(q, UrlQuestion)
    assert q.host == host


def test_eli_5_same_question_same_key_any_change_another() -> None:
    def key(server: str, params: JsonObject) -> str:
        q = read_question(params)
        assert not isinstance(q, QuestionRefused)
        return question_key(server, q)

    base = form(choice_schema("a", "b"))
    k = key("srv", base)
    assert k == key("srv", form(choice_schema("a", "b")))
    assert len(k) == 64
    others = [
        key("other", base),
        key("srv", form(choice_schema("a", "b"), "Different")),
        key("srv", form(choice_schema("a", "c"))),
        key("srv", form(choice_schema("b", "a"))),
        key("srv", form(choice_schema("a", "b", name="other"))),
        key("srv", form({"type": "object"})),
        key("srv", url_q("https://a.b", "Pick one")),
    ]
    assert len({k, *others}) == len(others) + 1
    assert key("srv", url_q("https://a.b")) != key("srv", url_q("https://a.c"))
    assert key("srv", url_q("https://a.b")) != key("srv", url_q("https://a.b", "Other"))
    assert key("srv", url_q("https://a.b")) == key(
        "srv", url_q("https://a.b") | {"elicitationId": "e-2"}
    )


def test_eli_5_key_does_not_confuse_server_and_message() -> None:
    a = FormQuestion("b")
    b = FormQuestion("ab")
    assert question_key("a", a) != question_key("", b)


def test_eli_5_answer_accept_choice_carries_the_value() -> None:
    q = FormQuestion("m", "pick", ("a", "b"))
    assert answer_result(q, "accept", "b") == {"action": "accept", "content": {"pick": "b"}}


def test_eli_5_answer_accept_without_field_has_no_content() -> None:
    assert answer_result(FormQuestion("m"), "accept") == {"action": "accept"}
    assert answer_result(UrlQuestion("m", "https://a.b", "a.b", "e"), "accept") == {
        "action": "accept"
    }


@pytest.mark.parametrize("action", ["decline", "cancel"])
def test_eli_5_answer_decline_and_cancel_carry_nothing_else(action: str) -> None:
    q = FormQuestion("m", "pick", ("a",))
    assert answer_result(q, action, "a") == {"action": action}  # type: ignore[arg-type]


@pytest.mark.parametrize("choice", [None, "z"])
def test_eli_5_answer_with_a_choice_not_offered_is_an_error(choice: str | None) -> None:
    with pytest.raises(ElicitationAnswerError):
        answer_result(FormQuestion("m", "pick", ("a",)), "accept", choice)
