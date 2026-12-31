"""Acceptance tests for a client's tasks over the API (docs/PLAN.md, CONN 55, 57, 58, 62)."""

import asyncio
import tempfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentos.core.config import ConfigError, parse_config
from agentos.core.devices import DeviceKind
from agentos.core.ids import TaskId
from agentos.core.models import ToolCall
from tests.server.harness import KEY, Server, serving
from tests.support.model import calls, says

pytestmark = pytest.mark.anyio

START = "start_client_task"
OTHER_ID = "0198a1b2-0000-7000-8000-000000000000"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def reply(answer: str) -> dict[str, object]:
    return {"answer": answer, "channel": "desktop"}


async def waiting(server: Server, token: str, count: int = 1) -> list[dict[str, object]]:
    """Waits until the device sees `count` requests on the list, and returns them."""
    for _ in range(500):
        found = (await server.request("GET", "/approvals", token)).json()["approvals"]
        if len(found) >= count:
            return found
        await asyncio.sleep(0.01)
    raise AssertionError("nothing was ever asked")


def kinds(server: Server, task_id: str) -> list[str]:
    return [e.kind for e in server.runtime.audit.for_task(TaskId.parse(task_id))]


async def test_conn_55_a_client_task_waits_for_the_user_and_its_prompt_is_shown_whole_and_redacted(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("done"), approvals=True) as s:
        client, device = s.pair_directly("robot", DeviceKind.CLIENT), s.pair_directly("phone")
        prompt = f"send the report {KEY} " + "z" * 300
        task_id = await s.send(client, prompt)
        view = (await s.request("GET", f"/tasks/{task_id}", client)).json()
        assert (view["status"], view["waiting"]) == ("running", START)
        (seen,) = await waiting(s, device)
        assert (seen["tool"], seen["task"]) == (START, task_id)
        summary = str(seen["summary"])
        assert summary.startswith("Start a task from robot: send the report ")
        assert summary.endswith("z" * 300)
        assert KEY not in summary
        assert "robot" in str(seen["reason"])
        assert "model_call" not in kinds(s, task_id)
        await s.request("POST", f"/approvals/{seen['id']}", device, json=reply("approve"))
        assert (await s.ended(client, task_id))["reply"] == "done"


@pytest.mark.parametrize("how", ["deny", "cancel", "timeout"])
async def test_conn_55_no_cancel_or_no_answer_ends_the_task_with_nothing_run(
    tmp_path: Path, how: str
) -> None:
    options = {"approval_timeout_secs": 0.05} if how == "timeout" else None
    async with serving(tmp_path, says("never"), approvals=True, options=options) as s:
        client, device = s.pair_directly("robot", DeviceKind.CLIENT), s.pair_directly("phone")
        task_id = await s.send(client, "do it")
        if how == "deny":
            (seen,) = await waiting(s, device)
            await s.request("POST", f"/approvals/{seen['id']}", device, json=reply("deny"))
        if how == "cancel":
            await s.request("POST", f"/tasks/{task_id}/cancel", client)
        ended = await s.ended(client, task_id)
        if how == "cancel":
            assert ended["status"] == "cancelled"
        else:
            assert ended["status"] == "failed"
            assert str(ended["reason"]).startswith("refused")
        assert "model_call" not in kinds(s, task_id)
        assert (await s.request("GET", "/approvals", device)).json() == {"approvals": []}
        assert "waiting" not in (await s.request("GET", f"/tasks/{task_id}", client)).json()


async def test_conn_58_a_risky_step_shows_the_callers_view_only_the_tools_name(
    tmp_path: Path,
) -> None:
    target = tmp_path / "work" / "old.txt"
    target.parent.mkdir()
    target.write_text("x")
    script = (calls(ToolCall("c1", "delete_file", {"path": str(target)})), says("fine"))
    async with serving(tmp_path / "home", *script, approvals=True, allowed=target.parent) as s:
        client, device = s.pair_directly("robot", DeviceKind.CLIENT), s.pair_directly("phone")
        task_id = await s.send(client, "clean up")
        (start,) = await waiting(s, device)
        await s.request("POST", f"/approvals/{start['id']}", device, json=reply("approve"))
        (risky,) = [r for r in await waiting(s, device) if r["tool"] == "delete_file"]
        before = (await s.request("GET", f"/tasks/{task_id}", client)).json()
        assert before["waiting"] == "delete_file"
        assert str(target) not in str(before)
        assert str(risky["reason"]) not in str(before)
        listed = (await s.request("GET", "/tasks", client)).json()["tasks"]
        assert [t["waiting"] for t in listed] == ["delete_file"]
        await s.request("POST", f"/approvals/{risky['id']}", device, json=reply("deny"))
        await s.ended(client, task_id)
        assert target.exists()


async def test_conn_58_each_task_shows_only_what_it_is_waiting_on_itself(tmp_path: Path) -> None:
    target = tmp_path / "work" / "old.txt"
    target.parent.mkdir()
    target.write_text("x")
    script = (calls(ToolCall("c1", "delete_file", {"path": str(target)})), says("fine"))
    async with serving(
        tmp_path / "home", *script, max_running=8, approvals=True, allowed=target.parent
    ) as s:
        client, device = s.pair_directly("robot", DeviceKind.CLIENT), s.pair_directly("phone")
        first = await s.send(client, "clean up")
        (start,) = await waiting(s, device)
        await s.request("POST", f"/approvals/{start['id']}", device, json=reply("approve"))
        await waiting(s, device)
        second = await s.send(client, "another")
        views = {
            t: (await s.request("GET", f"/tasks/{t}", client)).json()["waiting"]
            for t in (first, second)
        }
        assert views == {first: "delete_file", second: START}
        for found in await waiting(s, device, 2):
            await s.request("POST", f"/approvals/{found['id']}", device, json=reply("deny"))


async def test_conn_62_a_client_has_two_tasks_by_default_and_the_limit_frees_when_one_ends(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("a"), max_running=8, approvals=True) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        device = s.pair_directly("phone")
        first = await s.send(robot, "one")
        await s.send(robot, "two")
        refused = await s.request("POST", "/tasks", robot, json={"text": "three"})
        assert refused.status_code == 429
        assert "running or waiting" in refused.json()["error"]
        start = (await waiting(s, device, 2))[0]
        await s.request("POST", f"/approvals/{start['id']}", device, json=reply("deny"))
        await s.ended(robot, first)
        assert (await s.request("POST", "/tasks", robot, json={"text": "four"})).status_code == 202


async def test_conn_62_the_limit_is_per_client_and_never_applies_to_devices(
    tmp_path: Path,
) -> None:
    options = {"max_tasks_per_client": 1}
    async with serving(tmp_path, max_running=8, approvals=True, options=options) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        other = s.pair_directly("other", DeviceKind.CLIENT)
        phone = s.pair_directly("phone")
        await s.send(robot, "one")
        assert (await s.request("POST", "/tasks", robot, json={"text": "x"})).status_code == 429
        assert (await s.request("POST", "/tasks", other, json={"text": "x"})).status_code == 202
        for _ in range(3):
            assert (await s.request("POST", "/tasks", phone, json={"text": "x"})).status_code == 202


async def test_conn_57_a_client_sending_cancelling_listing_and_answering_never_starts_anything(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, max_running=8, approvals=True) as s:
        client = s.pair_directly("robot", DeviceKind.CLIENT)
        task_id = await s.send(client, "go")
        listed = (await s.request("GET", "/approvals", client)).status_code
        answer = await s.request("POST", f"/approvals/{OTHER_ID}", client, json=reply("approve"))
        assert (listed, answer.status_code) == (403, 403)
        assert (await s.request("GET", f"/tasks/{task_id}", client)).json()["status"] == "running"
        assert "model_call" not in kinds(s, task_id)
        await s.request("POST", f"/tasks/{task_id}/cancel", client)


_text = st.text(st.characters(codec="ascii", categories=("L", "N", "P")), max_size=20)
_bodies = st.one_of(
    st.none(),
    st.fixed_dictionaries({}, optional={"answer": _text, "channel": _text, "comment": _text}),
    st.fixed_dictionaries(
        {"answer": st.sampled_from(["approve", "deny"]), "channel": st.just("desktop")}
    ),
)
_ops = st.one_of(
    st.tuples(st.just("send"), _text),
    st.tuples(st.just("list"), st.none()),
    st.tuples(st.just("read"), st.integers(0, 3)),
    st.tuples(st.just("cancel"), st.integers(0, 3)),
    st.tuples(st.just("approvals"), st.none()),
    st.tuples(st.just("answer"), _bodies),
)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(_ops, max_size=10))
def test_conn_57_no_call_a_client_makes_starts_a_model_call_or_runs_a_risky_tool(
    ops: list[tuple[str, object]],
) -> None:
    async def go() -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            target = home / "work" / "old.txt"
            target.parent.mkdir(parents=True)
            target.write_text("x")
            risky = calls(ToolCall("c1", "delete_file", {"path": str(target)}))
            script = [risky, says("done")] * 8
            async with serving(
                home / "home", *script, max_running=8, approvals=True, allowed=target.parent
            ) as s:
                client = s.pair_directly("robot", DeviceKind.CLIENT)
                ids: list[str] = []
                for op, arg in ops:
                    if op == "send":
                        r = await s.request("POST", "/tasks", client, json={"text": f"t {arg}"})
                        ids += [str(r.json()["id"])] if r.status_code == 202 else []
                    elif op == "list":
                        await s.request("GET", "/tasks", client)
                    elif op in ("read", "cancel") and ids:
                        assert isinstance(arg, int)
                        path = f"/tasks/{ids[arg % len(ids)]}" + (
                            "/cancel" if op == "cancel" else ""
                        )
                        await s.request("GET" if op == "read" else "POST", path, client)
                    elif op == "approvals":
                        await s.request("GET", "/approvals", client)
                    elif op == "answer":
                        await s.request("POST", f"/approvals/{OTHER_ID}", client, json=arg)
                await asyncio.sleep(0.02)
                assert target.exists()
                for task_id in ids:
                    assert not {"model_call", "tool_called"} & set(kinds(s, task_id))
                for task_id in ids:
                    await s.request("POST", f"/tasks/{task_id}/cancel", client)

    asyncio.run(go())


def test_conn_62_the_per_client_limit_defaults_to_two_and_is_one_or_more() -> None:
    model = 'model = "ollama:llama3:8b"\n'
    assert parse_config(model).server.max_tasks_per_client == 2
    assert (
        parse_config(model + "[server]\nmax_tasks_per_client = 5\n").server.max_tasks_per_client
        == 5
    )
    for bad in ("0", "-1", "2.5", '"2"', "1000"):
        with pytest.raises(ConfigError):
            parse_config(model + f"[server]\nmax_tasks_per_client = {bad}\n")


async def test_conn_58_a_new_client_with_a_revoked_clients_name_sees_none_of_its_work(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("old reply"), says("new reply")) as s:
        old = s.pair_directly("bot", DeviceKind.CLIENT)
        device = s.pair_directly("phone")
        task_id = await s.send(old, "old work")
        await s.ended(old, task_id)
        stream = await s.stream(old)
        assert s.devices.revoke("bot")
        new = s.pair_directly("bot", DeviceKind.CLIENT)
        assert (await s.request("GET", "/tasks", new)).json()["tasks"] == []
        assert (await s.request("GET", f"/tasks/{task_id}", new)).status_code == 404
        assert (await s.request("POST", f"/tasks/{task_id}/cancel", new)).status_code == 404
        # the user's device still sees it
        assert (await s.request("GET", f"/tasks/{task_id}", device)).status_code == 200
        await stream.close()
        own = await s.send(new, "new work")
        listed = (await s.request("GET", "/tasks", new)).json()["tasks"]
        assert [t["id"] for t in listed] == [own]
