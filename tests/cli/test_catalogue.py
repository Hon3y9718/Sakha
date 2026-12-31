"""Acceptance tests for the catalogue (docs/PLAN.md, ACC 11 and 12)."""

import asyncio
import sys
from collections.abc import Awaitable
from pathlib import Path

from agentos.cli.catalogue import about_text, entries, setup_text
from agentos.cli.runtime import Runtime, build_runtime, switch_model
from agentos.cli.slash import COMMANDS, WIZARDS
from agentos.cli.usage import CLI_COMMANDS, USAGE
from agentos.core.config import parse_config
from agentos.core.models import ModelSpec, Provider
from agentos.core.secrets import Secret
from tests.cli.test_runtime import FAKE_RUNNER, KEY, fixture
from tests.support.approval import ScriptedApprover
from tests.support.replies import InOrder, tool_call_reply
from tests.support.terminal import Terminal, configured
from tests.support.transport import FixtureTransport


def _names(kind: str) -> set[str]:
    return {e.name for e in entries() if e.kind == kind}


def _started(tmp_path: Path, transport: FixtureTransport | None = None) -> Awaitable[Runtime]:
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    config = parse_config(f'model = "openai:gpt-test"\n[files]\nallowed = ["{work}"]\n')
    return build_runtime(
        config,
        home=home,
        user_home=tmp_path,
        key=Secret(KEY),
        transport=transport or FixtureTransport(reply=fixture("openai")),
        trash=lambda _path: None,
        runner_command=[sys.executable, FAKE_RUNNER, "check_ok"],
    )


def test_acc_11_every_cli_and_slash_command_and_wizard_is_in_the_catalogue() -> None:
    listed = _names("commands") | _names("wizards")
    assert {c.usage for c in CLI_COMMANDS} <= listed
    assert {f"/{name}" for name, _ in COMMANDS} <= listed
    assert {name for name, _ in COMMANDS} >= WIZARDS
    assert {f"/{name}" for name in WIZARDS} <= _names("wizards")
    assert all(c.usage in USAGE for c in CLI_COMMANDS)


def test_acc_11_every_tool_the_runtime_registers_is_in_the_catalogue(tmp_path: Path) -> None:
    async def go() -> tuple[str, ...]:
        runtime = await _started(tmp_path)
        runtime.close()
        return runtime.tool_names

    assert set(asyncio.run(go())) <= _names("tools")


def test_acc_11_every_feature_page_is_in_the_catalogue() -> None:
    pages = [p for p in Path("docs/features").glob("*.md") if p.name != "README.md"]
    text = "\n".join(e.text for e in entries() if e.kind == "features")
    assert pages
    assert all(f"docs/features/{p.name}" in text for p in pages)


def test_acc_11_catalogue_text_is_escaped(tmp_path: Path) -> None:
    folder = tmp_path / "features"
    folder.mkdir()
    (folder / "x.md").write_text("# Odd\u202etitle\n**What:** hides\x1b[31m things\n")
    shown = about_text("features", features_dir=folder)
    assert "\u202e" not in shown
    assert "\x1b" not in shown
    assert "\\u{202E}" in shown


def test_acc_12_a_topic_gives_its_entries_and_a_name_gives_one() -> None:
    assert "agentos keys" in about_text("wizards")
    assert "read_file" in about_text("tools")
    assert about_text("/keys").startswith("/keys:")
    assert about_text("agentos keys").startswith("agentos keys:")
    assert about_text("read_file").startswith("read_file:")


def test_acc_12_an_unknown_topic_lists_the_valid_ones() -> None:
    shown = about_text("nonsense")
    assert all(topic in shown for topic in ("commands", "wizards", "tools", "features", "setup"))


def test_acc_12_setup_shows_the_setup_and_never_the_key() -> None:
    shown = setup_text(model="openai:m", key_set=True, folders=["/w"], tools_on=["glob"])
    assert about_text("setup", shown) == shown
    assert "a key is set" in shown
    assert "/w" in shown
    assert "glob" in shown


def test_acc_12_agentos_help_with_a_topic_prints_what_the_tool_returns(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("help", "wizards") == 0
    assert term.out == [about_text("wizards")]
    assert not term.agentos.exists()  # help writes nothing


def test_acc_12_agentos_help_with_no_topic_shows_the_usage_and_how_to_ask_for_topics() -> None:
    assert "topics for help" in USAGE


def test_acc_12_the_agent_can_call_about_agentos_without_asking_and_it_changes_nothing(
    tmp_path: Path,
) -> None:
    transport = InOrder(tool_call_reply("about_agentos", topic="wizards"), fixture("openai"))
    approver = ScriptedApprover()

    async def go() -> str:
        runtime = await _started(tmp_path, transport)
        try:
            task, _status = await runtime.run_task("what can you do?", approver=approver)
            returned = [e for e in runtime.audit.for_task(task.id) if e.kind == "tool_returned"]
            return str(returned[0].detail["output"])
        finally:
            runtime.close()

    output = asyncio.run(go())
    assert approver.requests == []
    assert output == about_text("wizards")
    assert list((tmp_path / "work").iterdir()) == []
    assert "about_agentos" in str(transport.sent[0].body)


def test_acc_12_setup_names_the_model_chosen_after_a_switch(tmp_path: Path) -> None:
    transport = InOrder(tool_call_reply("about_agentos", topic="setup"), fixture("openai"))

    async def go() -> str:
        runtime = await _started(tmp_path, transport)
        try:
            switch_model(runtime, ModelSpec(Provider.OPENAI, "gpt-switched"), Secret(KEY))
            task, _status = await runtime.run_task("setup?", approver=ScriptedApprover())
            returned = [e for e in runtime.audit.for_task(task.id) if e.kind == "tool_returned"]
            return str(returned[0].detail["output"])
        finally:
            runtime.close()

    shown = asyncio.run(go())
    assert "openai:gpt-switched" in shown
    assert "gpt-test" not in shown
    assert KEY not in shown


def test_acc_12_agentos_help_setup_names_what_the_doctor_found_and_never_the_key(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    term.environ = {}
    assert term.run("help", "setup") == 0
    shown = "\n".join(term.out)
    assert "agentos keys" in shown
    assert KEY not in shown


def test_acc_12_agentos_help_setup_on_a_good_setup_says_no_problems(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert term.run("help", "setup") == 0
    assert "no problems found" in "\n".join(term.out)


def test_acc_12_chat_setup_keeps_its_lines_and_adds_the_doctor_findings(tmp_path: Path) -> None:
    async def go() -> str:
        runtime = await _started(tmp_path)
        try:
            runtime.findings = lambda: ["problem: the key", "  fix: run agentos keys"]
            return runtime.setup()
        finally:
            runtime.close()

    shown = asyncio.run(go())
    assert "Model: openai:gpt-test" in shown
    assert "Tools on:" in shown
    assert "problem: the key" in shown
    assert "agentos keys" in shown


def test_self_6_the_web_topic_gives_address_start_pairing_and_the_commands() -> None:
    shown = about_text("web")
    assert "http://127.0.0.1:8765" in shown
    assert "agentos serve" in shown
    assert "agentos devices add NAME --kind device" in shown
    assert "pairing page" in shown
    assert all(
        c in shown
        for c in ("agentos stop", "agentos status", "agentos serve --logs", "agentos remote")
    )


def test_self_6_the_web_topic_shows_the_configured_address() -> None:
    config = parse_config(
        'model = "openai:gpt-test"\n[server]\nlisten = "127.0.0.2"\nport = 9100\n'
    )
    shown = about_text("web", server=config.server)
    assert "http://127.0.0.2:9100" in shown
    assert "8765" not in shown


def test_self_6_the_web_topic_is_listed_as_a_topic() -> None:
    assert "web" in about_text("nonsense")


def test_self_6_the_system_prompt_describes_the_browser_interface(tmp_path: Path) -> None:
    transport = FixtureTransport(reply=fixture("openai"))

    async def go() -> None:
        runtime = await _started(tmp_path, transport)
        try:
            await runtime.run_task("hi", approver=ScriptedApprover())
        finally:
            runtime.close()

    asyncio.run(go())
    sent = str(transport.sent[0].body)
    assert "http://127.0.0.1:8765" in sent
    assert "agentos devices add NAME --kind device" in sent
