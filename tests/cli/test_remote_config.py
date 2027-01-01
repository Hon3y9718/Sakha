"""Acceptance tests for `agentos remote config` (docs/PLAN.md, SET 16)."""

import asyncio
import json
import tempfile
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.commands import USAGE, run_cli
from agentos.cli.remote import remote_config
from agentos.cli.startup import Env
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


def _sub(base: Path, name: str) -> Path:
    folder = base / name
    folder.mkdir()
    return folder


def _rows(*rows: dict[str, object]) -> dict[str, object]:
    return {"settings": list(rows), "keys": {"openai": True, "gemini": False}}


class Calls:
    """A pretend server: records each request and answers from a table of (method, path)."""

    def __init__(self, answers: dict[tuple[str, str], httpx.Response]) -> None:
        self.answers = answers
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        return self.answers.get(
            (request.method, request.url.path), httpx.Response(500, json={"error": "unplanned"})
        )

    @property
    def made(self) -> list[tuple[str, str]]:
        return [(r.method, r.url.path) for r in self.seen]


def _listing(*rows: dict[str, object]) -> httpx.Response:
    return httpx.Response(200, json=_rows(*rows))


async def test_set_16_show_prints_each_setting_with_its_default_and_when_it_applies(
    tmp_path: Path,
) -> None:
    server = Calls(
        {
            ("GET", "/api/config"): _listing(
                {"name": "model", "value": '"a"', "default": '"b"', "applies_now": True},
                {"name": "max_steps", "value": "3", "default": "9", "applies_now": False},
                {"name": "x", "value": "1", "default": "2", "applies_now": "yes"},
            )
        }
    )
    term = logged_in(tmp_path, httpx.MockTransport(server))
    assert await run(term, "show") == 0
    assert term.out == [
        'model = "a"  (default "b"; applies now)',
        "max_steps = 3  (default 9; after restart)",
        "x = 1  (default 2; after restart)",
        "key openai: set",
        "key gemini: not set",
    ]
    assert server.made == [("GET", "/api/config")]


async def test_set_16_show_escapes_what_the_server_sent(tmp_path: Path) -> None:
    server = Calls(
        {
            ("GET", "/api/config"): _listing(
                {"name": f"n{ESC}[31m", "value": f"v{ESC}", "default": f"d{ESC}", "applies_now": 1}
            )
        }
    )
    term = logged_in(tmp_path, httpx.MockTransport(server))
    assert await run(term, "show") == 0
    assert ESC not in term.printed


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json=[1]),
        httpx.Response(200, json={"settings": []}),
        httpx.Response(200, json={"keys": {}}),
    ],
)
async def test_set_16_a_reply_that_is_not_the_settings_is_reported_as_unexpected(
    tmp_path: Path, answer: httpx.Response
) -> None:
    term = logged_in(tmp_path, httpx.MockTransport(Calls({("GET", "/api/config"): answer})))
    assert await run(term, "show") == 1
    assert term.out == []
    assert term.err == ["the server sent something unexpected"]


async def test_set_16_a_refused_listing_and_a_dead_server_are_exit_one_with_one_line(
    tmp_path: Path,
) -> None:
    term = logged_in(tmp_path, httpx.MockTransport(Calls({})))
    assert await run(term, "show") == 1
    assert term.err == ["the server refused (500): unplanned"]

    def down(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    gone = logged_in(_sub(tmp_path, "other"), httpx.MockTransport(down))
    assert await run(gone, "show") == 1
    assert gone.err == ["could not reach the server"]


async def test_set_16_a_plain_setting_is_sent_as_one_change_with_its_name_quoted(
    tmp_path: Path,
) -> None:
    server = Calls(
        {
            ("GET", "/api/config"): _listing({"name": "a/b", "tier": "plain"}),
            ("PUT", "/api/config/a/b"): httpx.Response(200, json={"applies_now": True}),
        }
    )
    term = logged_in(tmp_path, httpx.MockTransport(server))
    assert await run(term, "set", "a/b", "7") == 0
    assert term.out == ["changed; applies now"]
    put = server.seen[-1]
    assert (put.method, put.url.raw_path) == ("PUT", b"/api/config/a%2Fb")
    assert json.loads(put.content) == {"value": "7"}
    assert [m for m, _ in server.made] == ["GET", "PUT"]


async def test_set_16_a_change_that_needs_a_restart_says_so_when_applies_now_is_not_true(
    tmp_path: Path,
) -> None:
    for n, body in enumerate(({"applies_now": False}, {}, {"applies_now": "true"})):
        server = Calls(
            {
                ("GET", "/api/config"): _listing({"name": "m", "tier": "plain"}),
                ("PUT", "/api/config/m"): httpx.Response(200, json=body),
            }
        )
        term = logged_in(_sub(tmp_path, str(n)), httpx.MockTransport(server))
        assert await run(term, "set", "m", "1") == 0
        assert term.out == ["changed; a restart of the server is needed"], body


async def test_set_16_a_widening_setting_goes_to_the_requests_route_and_never_changes_directly(
    tmp_path: Path,
) -> None:
    server = Calls(
        {
            ("GET", "/api/config"): _listing(
                {"name": "other", "tier": "widens"}, {"name": "files.allowed", "tier": "widens"}
            ),
            ("POST", "/api/config/requests"): httpx.Response(202, json={"id": "1"}),
        }
    )
    term = logged_in(tmp_path, httpx.MockTransport(server))
    assert await run(term, "set", "files.allowed", "/docs") == 0
    assert server.made == [("GET", "/api/config"), ("POST", "/api/config/requests")]
    assert json.loads(server.seen[-1].content) == {"name": "files.allowed", "value": "/docs"}
    assert len(term.out) == 1
    assert "approval" in term.out[0]


async def test_set_16_only_the_named_widening_setting_is_treated_as_widening(
    tmp_path: Path,
) -> None:
    server = Calls(
        {
            ("GET", "/api/config"): _listing(
                {"name": "other", "tier": "widens"}, {"name": "m", "tier": "plain"}
            ),
            ("PUT", "/api/config/m"): httpx.Response(200, json={"applies_now": True}),
        }
    )
    term = logged_in(tmp_path, httpx.MockTransport(server))
    assert await run(term, "set", "m", "1") == 0
    assert ("POST", "/api/config/requests") not in server.made


@pytest.mark.parametrize(
    ("status", "line"),
    [
        (400, "bad value"),
        (403, "bad value"),
        (500, "the server refused (500): bad value"),
        (401, "the server did not accept this computer: run `agentos remote add`"),
    ],
)
async def test_set_16_a_refused_change_prints_the_servers_reason_and_exits_one(
    tmp_path: Path, status: int, line: str
) -> None:
    rows = _listing({"name": "m", "tier": "plain"}, {"name": "w", "tier": "widens"})
    for name, route in (("m", ("PUT", "/api/config/m")), ("w", ("POST", "/api/config/requests"))):
        server = Calls(
            {
                ("GET", "/api/config"): rows,
                route: httpx.Response(status, json={"error": "bad value"}),
            }
        )
        term = logged_in(_sub(tmp_path, f"{status}{name}"), httpx.MockTransport(server))
        assert await run(term, "set", name, "1") == 1
        assert term.out == []
        assert term.err == [line]


async def test_set_16_a_widening_request_the_server_does_not_accept_with_202_is_refused(
    tmp_path: Path,
) -> None:
    server = Calls(
        {
            ("GET", "/api/config"): _listing({"name": "w", "tier": "widens"}),
            ("POST", "/api/config/requests"): httpx.Response(200, json={}),
        }
    )
    term = logged_in(tmp_path, httpx.MockTransport(server))
    assert await run(term, "set", "w", "1") == 1
    assert term.out == []


def _asking(term: Terminal, hidden: list[str], shown: list[str]) -> Env:
    """The terminal's env, recording the prompts of the hidden and the plain questions."""
    env = env_of(term)

    def secret(prompt: str) -> str:
        hidden.append(prompt)
        return term.answers.pop(0)

    def plain(prompt: str) -> str:
        shown.append(prompt)
        return term.answers.pop(0)

    return replace(env, ask_secret=secret, ask=plain)


def _key_server(confirm: httpx.Response | None = None) -> Calls:
    return Calls(
        {
            ("POST", "/api/keys/openai"): httpx.Response(200, json={"confirmation": "c1"}),
            ("POST", "/api/keys/openai/confirm"): confirm
            or httpx.Response(200, json={"provider": "openai", "set": True}),
        }
    )


async def test_set_16_the_key_is_asked_in_the_hidden_prompt_and_the_yes_in_the_plain_one(
    tmp_path: Path,
) -> None:
    server = _key_server()
    term = logged_in(tmp_path, httpx.MockTransport(server))
    term.answers.extend([f"  {SECRET}  ", " YES "])
    hidden: list[str] = []
    shown: list[str] = []
    env = _asking(term, hidden, shown)
    assert await remote_config(env, ["key", "openai"]) == 0
    assert len(hidden) == 1
    assert "openai" in hidden[0]
    assert SECRET not in hidden[0]
    assert len(shown) == 1
    assert "yes" in shown[0]
    assert server.made == [("POST", "/api/keys/openai"), ("POST", "/api/keys/openai/confirm")]
    assert json.loads(server.seen[0].content) == {"key": SECRET}
    assert json.loads(server.seen[1].content) == {"confirmation": "c1"}
    assert term.out == ["key set for openai"]


@pytest.mark.parametrize("answer", ["", "y", "no", "yes please", "ye"])
async def test_set_16_anything_but_yes_does_not_confirm_the_key(
    tmp_path: Path, answer: str
) -> None:
    server = _key_server()
    term = logged_in(tmp_path, httpx.MockTransport(server))
    term.answers.extend([SECRET, answer])
    assert await remote_config(_asking(term, [], []), ["key", "openai"]) == 1
    assert server.made == [("POST", "/api/keys/openai")]
    assert term.out == []
    assert term.err == ["the key was not saved"]


async def test_set_16_a_key_the_server_refuses_is_never_confirmed_and_never_printed(
    tmp_path: Path,
) -> None:
    server = Calls({("POST", "/api/keys/nope"): httpx.Response(400, json={"error": "not known"})})
    term = logged_in(tmp_path, httpx.MockTransport(server))
    term.answers.extend([SECRET])
    shown: list[str] = []
    assert await remote_config(_asking(term, [], shown), ["key", "nope"]) == 1
    assert shown == []
    assert term.err == ["not known"]
    assert SECRET not in term.printed


async def test_set_16_a_confirmation_the_server_refuses_or_garbles_is_an_error(
    tmp_path: Path,
) -> None:
    refused = _key_server(httpx.Response(400, json={"error": "expired"}))
    term = logged_in(tmp_path, httpx.MockTransport(refused))
    term.answers.extend([SECRET, "yes"])
    assert await remote_config(_asking(term, [], []), ["key", "openai"]) == 1
    assert term.err == ["expired"]
    assert not any("key set" in line for line in term.out)

    garbled = Calls({("POST", "/api/keys/openai"): httpx.Response(200, json={"confirmation": 5})})
    other = logged_in(_sub(tmp_path, "g"), httpx.MockTransport(garbled))
    other.answers.extend([SECRET, "yes"])
    assert await remote_config(_asking(other, [], []), ["key", "openai"]) == 1
    assert other.err == ["the server sent something unexpected"]
    assert garbled.made == [("POST", "/api/keys/openai")]


async def test_set_16_a_provider_name_is_quoted_in_the_key_route(tmp_path: Path) -> None:
    server = Calls({("POST", "/api/keys/a/b"): httpx.Response(400, json={"error": "no"})})
    term = logged_in(tmp_path, httpx.MockTransport(server))
    term.answers.extend([SECRET])
    assert await remote_config(_asking(term, [], []), ["key", "a/b"]) == 1
    assert server.seen[0].url.raw_path == b"/api/keys/a%2Fb"


@pytest.mark.parametrize(
    "words",
    [[], ["show", "x"], ["set"], ["set", "a"], ["set", "a", "b", "c"], ["key"], ["key", "a", "b"]],
)
async def test_set_16_wrong_words_are_a_usage_error_and_ask_the_server_nothing(
    tmp_path: Path, words: list[str]
) -> None:
    server = Calls({})
    term = logged_in(tmp_path, httpx.MockTransport(server))
    assert await remote_config(env_of(term), words) == 1
    assert term.err == ["remote config takes show, set NAME VALUE or key PROVIDER"]
    assert not [r for r in server.seen if r.method != "GET"]
