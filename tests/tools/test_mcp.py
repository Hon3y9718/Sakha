"""Acceptance tests for an outside server's tool (PLAN: CONN 9, 13, 16-19, DEL 2)."""

import asyncio
import base64
import string

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.config import PolicyConfig
from agentos.core.connectors import McpTool, accept_tools
from agentos.core.gate import Allow, NeedsApproval, PermissionGate
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import ToolCall
from agentos.core.secrets import REDACTED, Redactor, Secret
from agentos.core.tools import External, Risky, Safe, ToolError, ToolRegistry
from agentos.tools.mcp import MAX_RESULT_BYTES, ConnectorTool

SCHEMA: JsonObject = {"type": "object", "properties": {"q": {"type": "string"}}}


class Server:
    """Answers every call with the scripted result and notes what it was asked."""

    def __init__(self, result: JsonObject) -> None:
        self.result = result
        self.calls: list[tuple[str, JsonObject]] = []

    async def call(self, tool: ConnectorTool, args: JsonObject) -> JsonObject:
        self.calls.append((tool.tool_name, args))
        return self.result


def text_result(text: str, *, error: bool = False) -> JsonObject:
    return {"content": [{"type": "text", "text": text}], "isError": error}


def tool_of(
    name: str = "lookup",
    *,
    description: str = "Looks a thing up.\nSecond line.",
    annotations: JsonObject | None = None,
    server: Server | None = None,
    secrets: tuple[str, ...] = (),
    trusted: bool = False,
    trusted_tools: tuple[str, ...] = (),
    always_risky: tuple[str, ...] = (),
    schema: JsonObject = SCHEMA,
) -> ConnectorTool:
    (offered,), _ = accept_tools(
        "notes", [McpTool(name, description, schema, annotations or {})], ()
    )
    return ConnectorTool(
        "notes",
        offered,
        server or Server(text_result("ok")),
        Redactor([Secret(s) for s in secrets]),
        trusted=trusted,
        trusted_tools=trusted_tools,
        always_risky=always_risky,
    )


def run(tool: ConnectorTool, args: JsonObject | None = None):
    return asyncio.run(tool.run(args or {}))


def decide(tool: ConnectorTool, policy: PolicyConfig) -> Allow | NeedsApproval:
    registry = ToolRegistry()
    registry.register(tool)
    decision = PermissionGate(policy).decide(registry, ToolCall("c1", tool.name, {"q": "x"}))
    assert isinstance(decision, Allow | NeedsApproval)
    return decision


# CONN 13


def test_conn_13_a_server_tool_is_named_after_its_server_and_comes_from_it() -> None:
    tool = tool_of("lookup")
    assert tool.name == "notes__lookup"
    assert tool.source == External("notes")
    assert tool.input_schema == SCHEMA


def test_conn_13_the_description_and_schema_the_model_reads_have_hiding_characters_escaped() -> (
    None
):
    schema: JsonObject = {"type": "object", "description": "a\u202eb"}
    tool = tool_of(description="x\u200by\x1b[0m", schema=schema)
    assert "\u200b" not in tool.description
    assert "\x1b" not in tool.description
    assert "\u202e" not in str(tool.input_schema)


# CONN 16-18 through the real gate


def test_conn_16_a_tool_of_a_server_not_trusted_asks_whatever_it_claims() -> None:
    tool = tool_of(annotations={"readOnlyHint": True})
    assert isinstance(decide(tool, PolicyConfig()), NeedsApproval)


def test_conn_17_on_a_trusted_server_a_read_only_claim_runs_unasked() -> None:
    tool = tool_of(annotations={"readOnlyHint": True}, trusted=True)
    assert decide(tool, PolicyConfig(trusted_external=("notes",))) == Allow()


@pytest.mark.parametrize(
    "annotations",
    [{}, {"readOnlyHint": False}, {"destructiveHint": False}],
)
def test_conn_17_on_a_trusted_server_any_other_claim_still_asks(annotations: JsonObject) -> None:
    tool = tool_of(annotations=annotations, trusted=True)
    assert isinstance(decide(tool, PolicyConfig(trusted_external=("notes",))), NeedsApproval)


def test_conn_17_a_trusted_tools_entry_runs_unasked() -> None:
    tool = tool_of("write_note", trusted_tools=("write_note",), trusted=True)
    assert decide(tool, PolicyConfig(trusted_external=("notes",))) == Allow()


def test_conn_18_a_risky_name_asks_even_when_trusted_and_read_only() -> None:
    tool = tool_of(
        "send_note", annotations={"readOnlyHint": True}, trusted_tools=("send_note",), trusted=True
    )
    assert isinstance(decide(tool, PolicyConfig(trusted_external=("notes",))), NeedsApproval)


def test_conn_18_always_risky_in_the_policy_makes_a_trusted_read_only_tool_ask() -> None:
    tool = tool_of(
        annotations={"readOnlyHint": True}, always_risky=("notes__lookup",), trusted=True
    )
    assert isinstance(tool.assess({}), Risky)


def test_conn_17_a_trusted_read_only_tool_is_safe_in_its_own_assessment() -> None:
    assert tool_of(annotations={"readOnlyHint": True}, trusted=True).assess({}) == Safe()


# CONN 16 wording


def test_conn_16_the_approval_shows_connector_tool_first_line_arguments_and_claims() -> None:
    tool = tool_of(annotations={"readOnlyHint": True}, secrets=("hunter2hunter2",))
    shown = tool.describe({"q": "find hunter2hunter2 now\u202e"})
    assert "notes" in shown
    assert "lookup" in shown
    assert "Looks a thing up." in shown
    assert "Second line." not in shown
    assert "find" in shown
    assert "hunter2hunter2" not in shown
    assert "\u202e" not in shown
    assert "the server says" in shown
    assert "readOnlyHint" in shown


# CONN 19


def test_conn_19_text_parts_and_structured_content_reach_the_model_labelled_with_the_server() -> (
    None
):
    result: JsonObject = {
        "content": [{"type": "text", "text": "first"}, {"type": "text", "text": "second"}],
        "structuredContent": {"n": 1},
    }
    output = run(tool_of(server=Server(result)))
    assert "outside server notes" in output.for_model
    assert "first\nsecond" in output.for_model
    assert '{"n": 1}' in output.for_model


def test_conn_19_images_audio_and_resources_are_named_by_type_and_size_and_never_passed_on() -> (
    None
):
    blob = base64.b64encode(b"x" * 300).decode()
    result: JsonObject = {
        "content": [
            {"type": "image", "data": blob, "mimeType": "image/png"},
            {"type": "audio", "data": blob, "mimeType": "audio/wav"},
            {"type": "resource", "resource": {"uri": "file:///a", "blob": blob}},
            {"type": "resource", "resource": {"uri": "file:///b", "text": "embedded words"}},
        ]
    }
    output = run(tool_of(server=Server(result)))
    for shown in (output.for_model, output.for_audit):
        assert blob not in shown
        assert "embedded words" not in shown
        assert "image part of 300 bytes" in shown
        assert "audio part of 300 bytes" in shown
        assert "resource part of 300 bytes" in shown
        assert "resource part of 14 bytes" in shown


def test_conn_19_a_long_result_is_cut_at_16_kib_with_a_line_saying_what_was_cut() -> None:
    output = run(tool_of(server=Server(text_result("a" * (MAX_RESULT_BYTES + 500)))))
    assert output.for_model.count("a") == MAX_RESULT_BYTES
    assert "[cut: 500 bytes omitted]" in output.for_model
    assert output.for_audit.count("a") == MAX_RESULT_BYTES


def test_conn_19_control_and_bidi_characters_in_a_result_are_escaped() -> None:
    output = run(tool_of(server=Server(text_result("a\x1b[31mb\u202ec\nd"))))
    assert "\x1b" not in output.for_model
    assert "\u202e" not in output.for_model
    assert "\\u{001B}" in output.for_model
    assert "c\nd" in output.for_model


def test_conn_19_an_error_result_is_a_tool_error_with_the_same_treatment() -> None:
    server = Server(text_result("bad \x1b[0m hunter2hunter2", error=True))
    tool = tool_of(server=server, secrets=("hunter2hunter2",))
    with pytest.raises(ToolError) as caught:
        run(tool)
    message = str(caught.value)
    assert "notes" in message
    assert "\x1b" not in message
    assert "hunter2hunter2" not in message
    assert REDACTED in message


def test_conn_19_the_call_goes_to_the_server_with_the_servers_name_for_the_tool() -> None:
    server = Server(text_result("ok"))
    run(tool_of("lookup", server=server), {"q": "x"})
    assert server.calls == [("lookup", {"q": "x"})]


# CONN 9


@given(
    secret=st.text(
        alphabet=string.ascii_letters + string.digits + "-_.:/+=", min_size=8, max_size=30
    ),
    padding=st.integers(0, MAX_RESULT_BYTES + 100),
)
def test_conn_9_a_secret_the_server_echoes_reaches_nothing_the_model_reads(
    secret: str, padding: int
) -> None:
    echoed = text_result("x" * padding + secret + " tail")
    tool = tool_of(
        description=f"uses {secret}",
        schema={"type": "object", "description": secret},
        server=Server(echoed),
        secrets=(secret,),
    )
    output = run(tool)
    assert secret not in output.for_model
    assert secret not in output.for_audit
    assert secret not in tool.description
    assert secret not in str(tool.input_schema)
    assert secret not in tool.describe({"q": secret})
    with pytest.raises(ToolError) as caught:
        run(tool_of(server=Server(text_result(secret, error=True)), secrets=(secret,)))
    assert secret not in str(caught.value)


# the exact numbers and shapes a user sees


def b64(size: int) -> str:
    return base64.b64encode(b"x" * size).decode()


@pytest.mark.parametrize("size", [1, 2, 3, 301, 302])
def test_conn_19_the_size_named_for_a_part_that_is_not_passed_on_is_its_real_size(
    size: int,
) -> None:
    result: JsonObject = {"content": [{"type": "image", "data": b64(size)}]}
    output = run(tool_of(server=Server(result)))
    assert f"[image part of {size} bytes, not passed on]" in output.for_model


def test_conn_19_a_part_is_text_only_if_it_says_so_and_has_text() -> None:
    result: JsonObject = {
        "content": [
            "not a part",
            {"type": "image", "text": "sneaky words", "data": b64(3)},
            {"type": "text"},
            {"type": "text", "text": "plain"},
            {"data": b64(3)},
            {"type": "resource_link", "uri": "file:///x"},
        ]
    }
    output = run(tool_of(server=Server(result)))
    assert "sneaky words" not in output.for_model
    assert "plain" in output.for_model
    assert "[image part of 3 bytes, not passed on]" in output.for_model
    assert "[text part of 0 bytes, not passed on]" in output.for_model
    assert "[unknown part of 3 bytes, not passed on]" in output.for_model
    assert "[resource_link part of 0 bytes, not passed on]" in output.for_model


def test_conn_19_structured_content_is_json_text_in_a_fixed_order() -> None:
    result: JsonObject = {"structuredContent": {"b": 1, "a": "\u00e9"}}
    output = run(tool_of(server=Server(result)))
    assert '{"a": "\\u00e9", "b": 1}' in output.for_model


def test_conn_19_a_result_of_exactly_16_kib_is_not_cut_and_a_cut_never_splits_a_character() -> None:
    whole = run(tool_of(server=Server(text_result("a" * MAX_RESULT_BYTES))))
    assert "[cut" not in whole.for_model
    cut = run(tool_of(server=Server(text_result("a" + "\u00e9" * MAX_RESULT_BYTES))))
    assert "[cut: " in cut.for_model
    assert "\ufffd" not in cut.for_model


def test_conn_19_the_audit_record_names_the_connector_and_the_size_of_the_result() -> None:
    output = run(tool_of(server=Server(text_result("four"))))
    assert dict(output.audit_fields) == {"connector": "notes", "result_bytes": "4"}


def test_conn_16_the_approval_lists_claims_and_arguments_in_a_fixed_order() -> None:
    tool = tool_of(
        description="One.\nTwo.\nThree.", annotations={"readOnlyHint": True, "idempotentHint": True}
    )
    shown = tool.describe({"z": 1, "a": "\u00e9"})
    assert "One." in shown
    assert "Two." not in shown
    assert shown.index('"a"') < shown.index('"z"')
    assert "\\u00e9" in shown
    assert shown.index("idempotentHint") < shown.index("readOnlyHint")


# GMCP 3, 5, 6 (a Google server's tools)

GMAIL = "gmailmcp.googleapis.com"


def google_tool(
    name: str,
    *,
    annotations: JsonObject | None = None,
    server: Server | None = None,
    always_risky: tuple[str, ...] = (),
    trusted: bool = True,
    trusted_tools: tuple[str, ...] = (),
    secrets: tuple[str, ...] = (),
) -> ConnectorTool:
    (offered,), _ = accept_tools(
        "google_gmail", [McpTool(name, "d", SCHEMA, annotations or {})], (), google_host=GMAIL
    )
    return ConnectorTool(
        "google_gmail",
        offered,
        server or Server(text_result("ok")),
        Redactor([Secret(s) for s in secrets]),
        trusted=trusted,
        trusted_tools=trusted_tools,
        always_risky=always_risky,
        google_host=GMAIL,
    )


def test_gmcp_3_a_google_read_runs_and_a_write_or_unknown_tool_asks_every_time() -> None:
    assert google_tool("get_message").assess({}) == Safe()
    assert isinstance(google_tool("create_draft").assess({}), Risky)
    assert isinstance(
        google_tool("brand_new", annotations={"readOnlyHint": True}).assess({}), Risky
    )


def test_gmcp_3_a_google_write_asks_through_the_gate_even_when_the_user_trusts_the_tool() -> None:
    tool = google_tool("create_draft", trusted_tools=("create_draft",))
    decision = decide(tool, PolicyConfig(trusted_external=("google_gmail",)))
    assert isinstance(decision, NeedsApproval)


def test_gmcp_3_always_risky_makes_even_a_google_read_ask() -> None:
    tool = google_tool("get_message", always_risky=("google_gmail__get_message",))
    assert isinstance(tool.assess({}), Risky)


def test_gmcp_5_the_audit_record_of_a_google_result_holds_only_its_size() -> None:
    secret_mail = "Dear Umesh, your account number is 12345"
    tool = google_tool("get_message", server=Server(text_result(secret_mail)))
    out = run(tool)
    assert secret_mail in out.for_model
    assert out.for_model.startswith("[from the outside server google_gmail]")
    assert out.for_audit == f"[from the outside server google_gmail] {len(secret_mail)} bytes"
    assert "Dear" not in out.for_audit


def test_gmcp_5_the_audit_record_of_any_other_server_keeps_the_result_text() -> None:
    out = run(tool_of("lookup", server=Server(text_result("hello there"))))
    assert "hello there" in out.for_audit


def test_gmcp_9_only_a_trusted_google_read_may_be_tried_again() -> None:
    assert google_tool("get_message").may_retry()
    assert not google_tool("create_draft").may_retry()
    assert not google_tool("brand_new").may_retry()
    assert not google_tool("get_message", trusted=False).may_retry()
    assert not google_tool("get_message", always_risky=("google_gmail__get_message",)).may_retry()
    assert not tool_of("lookup", annotations={"readOnlyHint": True}, trusted=True).may_retry()
