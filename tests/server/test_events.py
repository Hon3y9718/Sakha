"""Acceptance tests for the event stream (docs/PLAN.md, SRV 4, 16 to 19)."""

import asyncio
from pathlib import Path

import pytest

from agentos.core.devices import DeviceKind
from agentos.core.models import ModelError, ModelResponse, ToolCall
from tests.server.harness import HANG, KEY, EventStream, Server, serving, yes_to_start
from tests.support.logs import capturing, data
from tests.support.model import Streamed, calls, says

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def run_task(server: Server, token: str, text: str = "hi") -> str:
    task_id = await server.send(token, text)
    await server.ended(token, task_id)
    return task_id


async def kinds(stream: EventStream, count: int) -> list[str]:
    return [str((await stream.next_event())["event"]) for _ in range(count)]


def deletion(home: Path) -> tuple[Path, tuple[ModelResponse, ModelResponse]]:
    """A file in an allowed folder and a model that asks to delete it, then says it is done."""
    target = home / "work" / "old.txt"
    target.parent.mkdir()
    target.write_text("x")
    return target, (calls(ToolCall("c1", "delete_file", {"path": str(target)})), says("done"))


async def waiting_request(server: Server, token: str) -> str:
    for _ in range(500):
        found = (await server.request("GET", "/approvals", token)).json()["approvals"]
        if found:
            return str(found[0]["id"])
        await asyncio.sleep(0.01)
    raise AssertionError("nothing was ever asked")


async def deny(server: Server, token: str, request_id: str) -> None:
    body = {"answer": "deny", "channel": "desktop", "comment": "no thanks"}
    await server.request("POST", f"/approvals/{request_id}", token, json=body)


async def test_srv_16_a_device_follows_a_task_from_its_start_to_its_end(tmp_path: Path) -> None:
    async with serving(tmp_path, says("all done")) as s:
        token = s.pair_directly("laptop")
        stream = await s.stream(token)
        assert stream.status == 200
        task_id = await run_task(s, token, "do it")
        started, said, finished = [await stream.next_event() for _ in range(3)]
        assert started["event"] == "task_started"
        assert started["data"] == {"task": task_id, "agent": "main", "step": 0, "text": "do it"}
        assert said["event"] == "model_text"
        assert said["data"] == {"task": task_id, "agent": "main", "step": 1, "text": "all done"}
        assert finished["event"] == "task_finished"
        assert finished["data"] == {
            "task": task_id,
            "agent": "main",
            "step": 1,
            "status": "succeeded",
            "reply": "all done",
        }
        ids = [int(str(e["id"])) for e in (started, said, finished)]
        assert ids == sorted(set(ids))
        await stream.close()


async def test_srv_16_tool_and_approval_events_come_in_the_order_they_happen(
    tmp_path: Path,
) -> None:
    target, script = deletion(tmp_path)
    async with serving(tmp_path / "home", *script, approvals=True, allowed=target.parent) as s:
        token = s.pair_directly("laptop")
        stream = await s.stream(token)
        task_id = await s.send(token, "clean up")
        events = [await stream.next_event() for _ in range(3)]
        assert [e["event"] for e in events] == ["task_started", "tool_started", "approval_asked"]
        where = {"task": task_id, "agent": "main", "step": 1}
        summary = events[1]["data"]["summary"]  # type: ignore[index]
        assert str(target) in summary
        assert events[1]["data"] == {
            **where,
            "call": "c1",
            "tool": "delete_file",
            "summary": summary,
        }
        asked = events[2]["data"]
        assert asked == {  # type: ignore[comparison-overlap]
            **where,
            "call": "c1",
            "tool": "delete_file",
            "summary": summary,
            "reason": asked["reason"],  # type: ignore[index]
        }
        assert asked["reason"]  # type: ignore[index]
        await deny(s, token, await waiting_request(s, token))
        answered = await stream.next_event()
        assert answered["event"] == "approval_answered"
        assert answered["data"] == {
            **where,
            "call": "c1",
            "answer": "denied",
            "comment": "no thanks",
        }
        finished = await stream.next_event()
        assert finished["event"] == "tool_finished"
        brief = finished["data"]["brief"]  # type: ignore[index]
        assert finished["data"] == {
            **where,
            "call": "c1",
            "tool": "delete_file",
            "ok": False,
            "brief": brief,
        }
        assert brief
        assert await kinds(stream, 2) == ["model_text", "task_finished"]
        await stream.close()


async def test_srv_16_a_task_that_fails_or_is_cancelled_says_so_when_it_finishes(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, Streamed(says(""), (), fail=ModelError("transport")), HANG) as s:
        token = s.pair_directly("laptop")
        stream = await s.stream(token)
        await run_task(s, token, "fails")
        failed = [await stream.next_event() for _ in range(2)][1]
        assert failed["event"] == "task_finished"
        assert failed["data"]["status"] == "failed"  # type: ignore[index]
        assert failed["data"]["reason"] == "model call failed: transport"  # type: ignore[index]
        task_id = await s.send(token, "cancelled")
        await s.request("POST", f"/tasks/{task_id}/cancel", token)
        ended = [await stream.next_event() for _ in range(2)][1]
        assert (ended["event"], ended["data"]["status"]) == ("task_finished", "cancelled")  # type: ignore[index]
        await stream.close()


async def test_srv_16_a_key_in_the_task_never_reaches_the_stream(tmp_path: Path) -> None:
    async with serving(tmp_path, says(f"here is {KEY}")) as s:
        token = s.pair_directly("laptop")
        stream = await s.stream(token)
        await run_task(s, token, f"use {KEY}")
        frames = [await stream.next() for _ in range(3)]
        assert KEY not in "".join(frames)
        await stream.close()


async def test_srv_17_a_client_gets_only_its_own_tasks_and_never_an_approval(
    tmp_path: Path,
) -> None:
    target, script = deletion(tmp_path)
    replies = (*script, says("theirs"), says("the device's"))
    async with serving(tmp_path / "home", *replies, approvals=True, allowed=target.parent) as s:
        mine = s.pair_directly("script", DeviceKind.CLIENT)
        other = s.pair_directly("other", DeviceKind.CLIENT)
        device = s.pair_directly("laptop")
        stream = await s.stream(mine)
        task_id = await s.send(mine, "mine")
        await yes_to_start(s, device)
        await deny(s, device, await waiting_request(s, device))
        await s.ended(mine, task_id)
        theirs = await s.send(other, "theirs")
        await yes_to_start(s, device)
        await s.ended(other, theirs)
        await run_task(s, device, "the device's")
        assert await kinds(stream, 5) == [
            "task_started",
            "tool_started",
            "tool_finished",
            "model_text",
            "task_finished",
        ]
        await asyncio.sleep(0.05)
        assert stream.frames.empty()
        await stream.close()


async def test_srv_17_a_clients_resumed_stream_has_no_approvals_or_other_tasks(
    tmp_path: Path,
) -> None:
    target, script = deletion(tmp_path)
    replies = (*script, says("theirs"))
    async with serving(tmp_path / "home", *replies, approvals=True, allowed=target.parent) as s:
        mine = s.pair_directly("script", DeviceKind.CLIENT)
        device = s.pair_directly("laptop")
        task_id = await s.send(mine, "mine")
        await yes_to_start(s, device)
        await deny(s, device, await waiting_request(s, device))
        await s.ended(mine, task_id)
        await run_task(s, device, "theirs")
        stream = await s.stream(mine, "0")
        assert await kinds(stream, 5) == [
            "task_started",
            "tool_started",
            "tool_finished",
            "model_text",
            "task_finished",
        ]
        await asyncio.sleep(0.05)
        assert stream.frames.empty()
        await stream.close()


async def test_srv_18_a_dropped_stream_resumes_after_the_last_id_it_saw(tmp_path: Path) -> None:
    async with serving(tmp_path, says("one"), says("two")) as s:
        token = s.pair_directly("laptop")
        first = await s.stream(token)
        await run_task(s, token, "first")
        seen = [await first.next_event() for _ in range(3)]
        await first.close()
        await run_task(s, token, "second")
        resumed = await s.stream(token, str(seen[-1]["id"]))
        events = [await resumed.next_event() for _ in range(3)]
        assert [e["event"] for e in events] == ["task_started", "model_text", "task_finished"]
        assert events[0]["data"]["text"] == "second"  # type: ignore[index]
        assert int(str(events[0]["id"])) == int(str(seen[-1]["id"])) + 1
        await resumed.close()


async def test_srv_18_with_nothing_missed_nothing_is_replayed(tmp_path: Path) -> None:
    async with serving(tmp_path, says("one")) as s:
        token = s.pair_directly("laptop")
        await run_task(s, token, "first")
        stream = await s.stream(token, "3")
        await s.ticks.put(None)
        assert await stream.next() == ": keep-alive\n\n"
        await stream.close()


@pytest.mark.parametrize("last", ["1", "2", "7", "99", "abc", "-1", "1.5"])
async def test_srv_18_an_id_the_buffer_no_longer_holds_is_told_to_reload_first(
    tmp_path: Path, last: str
) -> None:
    async with serving(tmp_path, says("a"), says("b"), options={"event_buffer": 3}) as s:
        token = s.pair_directly("laptop")
        await run_task(s, token, "first")
        await run_task(s, token, "second")
        stream = await s.stream(token, last)
        reload = await stream.next_event()
        assert (reload["event"], reload["id"]) == ("reload", "6")
        await stream.close()


async def test_srv_18_the_buffer_keeps_its_newest_events_so_a_close_id_still_resumes(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("a"), says("b"), options={"event_buffer": 3}) as s:
        token = s.pair_directly("laptop")
        await run_task(s, token, "first")
        await run_task(s, token, "second")
        stream = await s.stream(token, "3")  # events 4, 5 and 6 are kept
        assert await kinds(stream, 3) == ["task_started", "model_text", "task_finished"]
        await stream.close()


async def test_srv_18_events_older_than_ten_minutes_are_gone_and_the_stream_says_reload(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("a"), says("b")) as s:
        token = s.pair_directly("laptop")
        await run_task(s, token, "first")
        s.clock.advance(10 * 60_000 + 1)
        await run_task(s, token, "second")
        old = await s.stream(token, "1")
        assert (await old.next_event())["event"] == "reload"
        recent = await s.stream(token, "3")
        assert (await recent.next_event())["event"] == "task_started"
        await old.close()
        await recent.close()


async def test_srv_18_events_just_inside_ten_minutes_still_resume(tmp_path: Path) -> None:
    async with serving(tmp_path, says("a")) as s:
        token = s.pair_directly("laptop")
        await run_task(s, token, "first")
        s.clock.advance(10 * 60_000)
        stream = await s.stream(token, "1")
        assert (await stream.next_event())["event"] == "model_text"
        await stream.close()


async def test_srv_19_a_slow_reader_is_closed_and_never_holds_up_a_task(tmp_path: Path) -> None:
    script = (says("a"), says("b"), says("c"))
    async with serving(tmp_path, *script, options={"event_queue": 2}) as s:
        token = s.pair_directly("laptop")
        slow = await s.stream(token)
        slow.reading.clear()
        for text in ("one", "two", "three"):
            await asyncio.wait_for(run_task(s, token, text), timeout=5)
        slow.reading.set()
        assert await slow.closed()
        fresh = await s.stream(token, "0")
        assert (await fresh.next_event())["event"] == "task_started"
        await fresh.close()


async def test_srv_19_a_stream_that_keeps_up_stays_open(tmp_path: Path) -> None:
    script = (says("a"), says("b"), says("c"))
    async with serving(tmp_path, *script, options={"event_queue": 3}) as s:
        token = s.pair_directly("laptop")
        stream = await s.stream(token)
        for text in ("one", "two", "three"):
            await run_task(s, token, text)
            assert await kinds(stream, 3) == ["task_started", "model_text", "task_finished"]
        await s.ticks.put(None)
        assert await stream.next() == ": keep-alive\n\n"
        await stream.close()


async def test_srv_4_a_stream_closes_once_its_device_is_revoked(tmp_path: Path) -> None:
    async with serving(tmp_path) as s:
        token = s.pair_directly("phone")
        stream = await s.stream(token)
        await s.ticks.put(None)
        assert await stream.next() == ": keep-alive\n\n"  # open and well while paired
        await s.ticks.put(None)
        assert await stream.next() == ": keep-alive\n\n"  # and it goes on
        assert s.devices.revoke("phone")
        await s.ticks.put(None)
        assert await stream.closed()
        assert (await s.request("GET", "/approvals", token)).status_code == 401


async def test_srv_4_a_revoked_stream_gets_no_more_events(tmp_path: Path) -> None:
    async with serving(tmp_path, says("a")) as s:
        token = s.pair_directly("phone")
        other = s.pair_directly("laptop")
        stream = await s.stream(token)
        assert s.devices.revoke("phone")
        await run_task(s, other, "secret plans")
        assert await stream.closed()
        assert stream.frames.empty()


async def test_srv_4_a_device_paired_again_under_the_same_name_does_not_keep_the_old_stream(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as s:
        token = s.pair_directly("phone")
        stream = await s.stream(token)
        assert s.devices.revoke("phone")
        s.clock.advance(1000)
        s.pair_directly("phone")
        await s.ticks.put(None)
        assert await stream.closed()


async def test_srv_16_a_stream_without_a_valid_token_is_refused(tmp_path: Path) -> None:
    async with serving(tmp_path) as s:
        assert (await s.request("GET", "/events")).status_code == 401
        assert (await s.request("GET", "/events", "nope")).status_code == 401


async def test_srv_16_the_stream_is_server_sent_events_and_is_not_cached(tmp_path: Path) -> None:
    async with serving(tmp_path) as s:
        stream = await s.stream(s.pair_directly("laptop"))
        assert stream.headers["content-type"].startswith("text/event-stream")
        assert stream.headers["cache-control"] == "no-store"
        await stream.close()


async def test_srv_19_a_stream_nobody_wants_events_for_does_not_hide_them_from_the_next(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("a")) as s:
        client = s.pair_directly("script", DeviceKind.CLIENT)
        device = s.pair_directly("laptop")
        first = await s.stream(client)
        second = await s.stream(device)
        await run_task(s, device, "not the client's")
        assert await kinds(second, 3) == ["task_started", "model_text", "task_finished"]
        await first.close()
        await second.close()


async def test_srv_19_closing_a_full_stream_is_logged_with_the_device(tmp_path: Path) -> None:
    async with serving(tmp_path, says("a"), says("b"), options={"event_queue": 2}) as s:
        token = s.pair_directly("laptop")
        slow = await s.stream(token)
        slow.reading.clear()
        with capturing("agentos.events") as logged:
            await run_task(s, token, "one")
            await run_task(s, token, "two")
        full = [data(r) for r in logged.records if r.getMessage() == "event_stream_full"]
        assert full == [{"device": "laptop"}]
        slow.reading.set()
        await slow.close()


async def test_srv_19_a_stream_the_client_has_left_is_forgotten(tmp_path: Path) -> None:
    async with serving(tmp_path, says("a"), says("b"), options={"event_queue": 2}) as s:
        token = s.pair_directly("laptop")
        gone = await s.stream(token)
        await gone.close()
        with capturing("agentos.events") as logged:
            await run_task(s, token, "one")
            await run_task(s, token, "two")
        assert [r for r in logged.records if r.getMessage() == "event_stream_full"] == []
