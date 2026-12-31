"""Acceptance tests for `agentos remote config` (docs/PLAN.md, SET 16)."""

import asyncio
import tempfile
from pathlib import Path

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.commands import USAGE, run_cli
from agentos.cli.remote import remote_config
from tests.cli.test_remote import desktop, env_of, logged_in, pair
from tests.server.test_config_api import SECRET, wired
from tests.support.terminal import Terminal

pytestmark = pytest.mark.anyio

ESC = chr(0x1B)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def run(term: Terminal, *words: str) -> int:
    return await remote_config(env_of(term), list(words))


async def test_set_16_show_lists_each_setting_and_only_whether_a_key_is_set(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        term = await pair(tmp_path, w.server)
        assert await run(term, "show") == 0
        assert "model" in term.printed
        assert "applies now" in term.printed
        assert "after restart" in term.printed
        assert "openai" in term.printed
        assert "not set" in term.printed


async def test_set_16_a_plain_setting_says_it_applies_now_and_is_changed(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        term = await pair(tmp_path, w.server)
        assert await run(term, "set", "model", "openai:gpt-4.1") == 0
        assert "applies now" in term.printed
        assert "gpt-4.1" in w.config()


async def test_set_16_a_setting_that_needs_a_restart_says_so(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        term = await pair(tmp_path, w.server)
        assert await run(term, "set", "server.max_running_tasks", "3") == 0
        assert "restart" in term.printed
        assert "applies now" not in term.printed


async def test_set_16_a_widening_setting_becomes_a_request_for_approval_elsewhere(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        term = await pair(tmp_path, w.server)
        before = w.config()
        assert await run(term, "set", "shell.allowed_domains", "example.com") == 0
        assert "approval" in term.printed
        assert "your own device" in term.printed
        assert w.config() == before


async def test_set_16_a_refusal_is_one_plain_sentence(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        term = await pair(tmp_path, w.server)
        term.out.clear()
        assert await run(term, "set", "no.such.setting", "1") == 1
        assert term.out == []
        assert len(term.err) == 1
        assert "no.such.setting" in term.err[0]


async def test_set_16_server_text_is_escaped_for_the_terminal(tmp_path: Path) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": f"bad {ESC}[31mred"})

    term = logged_in(tmp_path, httpx.MockTransport(handle))
    assert await run(term, "set", "model", "x") == 1
    assert ESC not in term.printed


async def test_set_16_a_key_is_typed_hidden_confirmed_and_saved(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        term = await pair(tmp_path, w.server)
        term.answers.extend([SECRET, "yes"])
        assert await run(term, "key", "openai") == 0
        assert "key set for openai" in term.out
        assert SECRET not in term.printed
        term.out.clear()
        assert await run(term, "show") == 0
        assert SECRET not in term.printed
        assert any("openai" in line and "not set" not in line for line in term.out)


async def test_set_16_a_key_is_not_saved_unless_the_second_step_is_confirmed(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        term = await pair(tmp_path, w.server)
        term.answers.extend([SECRET, "no"])
        assert await run(term, "key", "openai") == 1
        assert "key set" not in term.printed
        assert SECRET not in term.printed
        term.out.clear()
        await run(term, "show")
        assert any("openai" in line and "not set" in line for line in term.out)


async def test_set_16_a_key_needs_a_terminal(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        term = await pair(tmp_path, w.server)
        term.interactive = False
        assert await run(term, "key", "openai") == 1
        assert "terminal" in term.printed


@given(key=st.text(alphabet="ABCDEFGHJKLMNPQRSTUVWXYZ0123456789", min_size=12, max_size=40))
def test_set_16_a_typed_key_goes_only_to_the_one_key_request(key: str) -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/api/keys/openai":
            return httpx.Response(200, json={"confirmation": "c1"})
        if request.url.path == "/api/keys/openai/confirm":
            return httpx.Response(200, json={"provider": "openai", "set": True})
        return httpx.Response(500, json={"error": "failed"})

    with tempfile.TemporaryDirectory() as folder:
        term = logged_in(Path(folder), httpx.MockTransport(handle))
        term.answers.extend([key, "yes"])
        assert asyncio.run(run(term, "key", "openai")) == 0
        assert key not in term.printed
        for request in seen:
            body = request.content.decode()
            if request.url.path == "/api/keys/openai":
                assert key in body
            else:
                assert key not in body
            assert key not in str(request.url)
            assert key not in str(request.headers)


def test_set_16_remote_config_with_wrong_words_is_a_usage_error(tmp_path: Path) -> None:
    term = desktop(tmp_path, httpx.MockTransport(lambda r: httpx.Response(500)))
    assert run_cli(("remote", "config", "bogus"), env_of(term)) == 2
    assert "remote config" in term.printed
    assert "remote config" in USAGE
