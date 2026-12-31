"""Acceptance tests for tokens today and cost unknown on the web (docs/PLAN.md, SET 3, 4)."""

from decimal import Decimal
from pathlib import Path

import pytest

from agentos.web.guard import WebSettings
from agentos.web.pages import StatusInfo
from tests.server.harness import T0, serving
from tests.web.test_pages import Read, get, put_log
from tests.web.test_session import paired_browser
from tests.web.test_shell import Shape

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def settings(**status: object) -> dict[str, object]:
    info = StatusInfo(model="openai:gpt-4.1-mini", **status)  # type: ignore[arg-type]
    return {"web": WebSettings("127.0.0.1", 8765), "status": info, "sandbox_works": True}


async def test_set_4_the_status_page_and_the_top_bar_show_tokens_today_of_the_budget(
    tmp_path: Path,
) -> None:
    options = settings(token_budget=500_000)
    async with serving(tmp_path, approvals=True, options=options, with_logs=True) as server:
        cookie = await paired_browser(server)
        put_log(server, T0 - 1000, "model_call", tokens_in=1000, tokens_out=234, cost=None)
        put_log(server, T0 - 1000, "model_call", tokens_in=100, tokens_out=0, cost=0.01)
        page = (await get(server, "/status", cookie)).text
        assert "1334 tokens today of 500000" in Shape(page).said()
        assert Read(page).table()["Tokens"] == "1334 tokens today of 500000"


async def test_set_3_a_call_with_no_price_shows_cost_unknown_never_zero_dollars(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, approvals=True, options=settings(), with_logs=True) as server:
        cookie = await paired_browser(server)
        put_log(server, T0 - 1000, "model_call", result="ok", tokens_in=5, tokens_out=5, cost=None)
        page = (await get(server, "/status", cookie)).text
        figures = Read(page).table()
        assert figures["Spend today"] == "cost unknown"
        assert figures["Spend this month"] == "cost unknown"
        assert "$0.00" not in Shape(page).said()
        assert "cost unknown today" in Shape(page).said()


async def test_set_3_a_priced_call_still_shows_its_dollars(tmp_path: Path) -> None:
    options = settings(daily_limit=Decimal("1.00"))
    async with serving(tmp_path, approvals=True, options=options, with_logs=True) as server:
        cookie = await paired_browser(server)
        put_log(server, T0 - 1000, "model_call", result="ok", tokens_in=5, tokens_out=5, cost=0.25)
        figures = Read((await get(server, "/status", cookie)).text).table()
        assert figures["Spend today"] == "$0.25 of $1.00"
