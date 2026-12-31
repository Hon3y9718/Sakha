"""Acceptance tests for the daily token budget and cost-unknown model calls (PLAN SET 3, 4)."""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from agentos.cli.home import DATABASE_NAME, prepare_home
from agentos.cli.runtime import build_runtime
from agentos.core.config import parse_config
from agentos.core.models import ToolCall
from agentos.core.secrets import Redactor, Secret
from agentos.store.logs import SqliteLogHandler
from tests.server.harness import KEY, Server
from tests.support.model import ScriptedModel, calls, says
from tests.support.terminal import FIXTURES
from tests.support.transport import FixtureTransport

pytestmark = pytest.mark.anyio

DEFAULT_MODEL = 'model = "openai:gpt-4.1-mini"\n[shell]\nenabled = false\n'
REACHED = "today's token budget of 1000 tokens is reached"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@asynccontextmanager
async def served(
    home: Path,
    model: ScriptedModel | None = None,
    budget: int | None = 1000,
    config: str = DEFAULT_MODEL,
) -> AsyncGenerator[Server]:
    """The server as `agentos serve` wires it: the meter has the budget and what the log holds."""
    prepare_home(home)
    runtime = await build_runtime(
        parse_config(config),
        home=home,
        user_home=home,
        key=Secret(KEY),
        transport=FixtureTransport(reply=(FIXTURES / "openai" / "reply_text.json").read_text()),
        trash=lambda _path: None,
        token_budget=budget,
    )
    if model:
        runtime.agent = runtime.agent.with_model(model)
    server = Server(runtime, home, 2, 4096, options={"spend": runtime.meter}, with_logs=True)
    try:
        yield server
    finally:
        runtime.close()


def log_tokens(home: Path, tokens_in: int, tokens_out: int) -> None:
    """A model call a earlier run of the server left in the log."""
    handler = SqliteLogHandler(home / DATABASE_NAME, Redactor([]))
    record = logging.LogRecord("t", logging.INFO, "", 0, "call", None, None)
    record.__dict__.update(
        event="model_call", data={"tokens_in": tokens_in, "tokens_out": tokens_out, "cost": None}
    )
    handler.emit(record)
    handler.close()


async def test_set_3_a_server_task_on_the_default_model_with_no_prices_finishes(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as server:
        token = server.pair_directly("laptop")
        task_id = await server.send(token, "say hello")
        assert (await server.ended(token, task_id))["status"] == "succeeded"


async def test_set_4_a_new_task_is_refused_once_the_budget_is_reached(tmp_path: Path) -> None:
    prepare_home(tmp_path)
    log_tokens(tmp_path, 900, 100)
    async with served(tmp_path) as server:
        token = server.pair_directly("laptop")
        refused = await server.request("POST", "/tasks", token, json={"text": "do it"})
        assert refused.status_code == 429
        assert refused.json() == {"error": REACHED}
        assert server.runtime.tasks.recent(server.runtime.user, 10) == []


async def test_set_4_tokens_used_before_a_restart_still_count(tmp_path: Path) -> None:
    async with served(tmp_path, budget=15) as server:
        token = server.pair_directly("laptop")
        first = await server.send(token, "one")
        assert (await server.ended(token, first))["status"] == "succeeded"
    async with served(tmp_path, budget=15) as server:  # a restart on the same home
        token = server.pair_directly("phone")
        refused = await server.request("POST", "/tasks", token, json={"text": "two"})
        assert refused.status_code == 429


async def test_set_4_under_the_budget_the_task_runs(tmp_path: Path) -> None:
    prepare_home(tmp_path)
    log_tokens(tmp_path, 500, 499)
    async with served(tmp_path) as server:
        token = server.pair_directly("laptop")
        task_id = await server.send(token, "go")
        assert (await server.ended(token, task_id))["status"] == "succeeded"


async def test_set_4_a_running_task_stops_before_its_next_model_call(tmp_path: Path) -> None:
    ask = calls(ToolCall("c1", "list_dir", {"path": "."}))  # 28 tokens, then a second call is due
    model = ScriptedModel(ask, says("never"))
    async with served(tmp_path, model, budget=20) as server:
        token = server.pair_directly("laptop")
        task_id = await server.send(token, "go")
        body = await server.ended(token, task_id)
        assert body["status"] == "failed"
        assert body["reason"] == "today's token budget of 20 tokens is reached"
        assert len(model.requests) == 1
