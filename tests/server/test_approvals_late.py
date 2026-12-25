"""Acceptance tests for answers that come too late (docs/PLAN.md, MOB 8)."""

from pathlib import Path

import pytest

from tests.server.harness import serving
from tests.server.test_approvals import answered, asked, delete_then_say, made

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.parametrize("first", ["desktop", "phone"])
async def test_mob_8_a_late_answer_says_which_channel_answered_first(
    tmp_path: Path, first: str
) -> None:
    target = made(tmp_path)
    async with serving(
        tmp_path / "home",
        *delete_then_say(target),
        approvals=True,
        allowed=target.parent,
    ) as s:
        token = s.pair_directly("laptop")
        task_id = await s.send(token, "clean up")
        seen = await asked(s, token)
        path = f"/approvals/{seen['id']}"
        await s.request("POST", path, token, json={"answer": "deny", "channel": first})
        await s.ended(token, task_id)
        other = "phone" if first == "desktop" else "desktop"
        late = await s.request("POST", path, token, json={"answer": "approve", "channel": other})
        assert (late.status_code, late.json()) == (
            409,
            {"result": "already_decided", "answered_on": first},
        )
        assert answered(s, task_id).detail["answer"] == "denied"


async def test_mob_8_an_answer_after_the_request_timed_out_says_it_ended(
    tmp_path: Path,
) -> None:
    target = made(tmp_path)
    async with serving(
        tmp_path / "home",
        *delete_then_say(target),
        approvals=True,
        allowed=target.parent,
        options={"approval_timeout_secs": 0.3},
    ) as s:
        token = s.pair_directly("laptop")
        task_id = await s.send(token, "clean up")
        seen = await asked(s, token)
        await s.ended(token, task_id)
        late = await s.request(
            "POST",
            f"/approvals/{seen['id']}",
            token,
            json={"answer": "approve", "channel": "phone"},
        )
        assert (late.status_code, late.json()) == (409, {"result": "ended"})
        assert target.exists()
