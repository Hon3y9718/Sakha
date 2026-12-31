"""Acceptance tests for approvals over the API (docs/PLAN.md, SRV 11 to 15)."""

import asyncio
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.core.audit import AuditEvent
from agentos.core.devices import DeviceKind
from agentos.core.ids import TaskId
from agentos.core.models import ModelResponse, ToolCall
from tests.server.harness import KEY, Server, serving, yes_to_start
from tests.support.model import calls, says

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def delete_then_say(target: Path, final: str = "all done") -> tuple[ModelResponse, ModelResponse]:
    return (calls(ToolCall("c1", "delete_file", {"path": str(target)})), says(final))


def made(home: Path) -> Path:
    """A file in a folder the agent may use, for it to ask about deleting."""
    target = home / "work" / "old.txt"
    target.parent.mkdir()
    target.write_text("x")
    return target


async def asked(server: Server, token: str) -> dict[str, object]:
    """Waits until the user's device sees one request waiting, and returns it."""
    for _ in range(500):
        found = (await server.request("GET", "/approvals", token)).json()["approvals"]
        if found:
            return found[0]
        await asyncio.sleep(0.01)
    raise AssertionError("nothing was ever asked")


def answered(server: Server, task_id: str) -> AuditEvent:
    events = server.runtime.audit.for_task(TaskId.parse(task_id))
    return [e for e in events if e.kind == "approval_answered"][-1]


def reply(answer: str, **more: object) -> dict[str, object]:
    return {"answer": answer, "channel": "desktop"} | more


async def test_srv_11_a_device_sees_the_full_request_and_the_first_answer_decides(
    tmp_path: Path,
) -> None:
    target = made(tmp_path)
    async with serving(
        tmp_path / "home", *delete_then_say(target), approvals=True, allowed=target.parent
    ) as s:
        laptop, phone = s.pair_directly("laptop"), s.pair_directly("phone")
        task_id = await s.send(laptop, "clean up")
        seen = await asked(s, phone)
        assert (seen["task"], seen["tool"], seen["agent"]) == (task_id, "delete_file", "main")
        assert str(target) in str(seen["summary"])
        assert seen["reason"]
        assert (await s.request("GET", "/approvals", laptop)).json()["approvals"] == [seen]
        first = await s.request("POST", f"/approvals/{seen['id']}", phone, json=reply("approve"))
        second = await s.request("POST", f"/approvals/{seen['id']}", laptop, json=reply("deny"))
        assert (first.status_code, first.json()) == (200, {"result": "accepted"})
        assert (second.status_code, second.json()) == (
            409,
            {"result": "already_decided", "answered_on": "desktop"},
        )
        assert (await s.ended(laptop, task_id))["reply"] == "all done"


async def test_srv_13_the_audit_names_the_user_the_channel_and_the_device_that_answered(
    tmp_path: Path,
) -> None:
    target = made(tmp_path)
    async with serving(
        tmp_path / "home", *delete_then_say(target), approvals=True, allowed=target.parent
    ) as s:
        phone = s.pair_directly("my-phone")
        task_id = await s.send(phone, "clean up")
        seen = await asked(s, phone)
        body = reply("approve", channel="phone")
        await s.request("POST", f"/approvals/{seen['id']}", phone, json=body)
        await s.ended(phone, task_id)
        event = answered(s, task_id)
        assert event.outcome == "ok"
        assert event.detail["answer"] == "approved"
        assert event.detail["channel"] == "phone"
        assert event.detail["device"] == "my-phone"
        assert event.detail["user"] == str(s.runtime.user.value)


async def test_srv_11_a_denial_with_a_comment_tells_the_model_and_is_audited(
    tmp_path: Path,
) -> None:
    target = made(tmp_path)
    async with serving(
        tmp_path / "home", *delete_then_say(target), approvals=True, allowed=target.parent
    ) as s:
        token = s.pair_directly("laptop")
        task_id = await s.send(token, "clean up")
        seen = await asked(s, token)
        await s.request(
            "POST", f"/approvals/{seen['id']}", token, json=reply("deny", comment="keep it")
        )
        await s.ended(token, task_id)
        event = answered(s, task_id)
        assert (event.outcome, event.detail["answer"], event.detail["comment"]) == (
            "denied",
            "denied",
            "keep it",
        )
        assert target.exists()


async def test_srv_12_a_client_can_neither_list_nor_answer_not_even_for_its_own_task(
    tmp_path: Path,
) -> None:
    target = made(tmp_path)
    async with serving(
        tmp_path / "home", *delete_then_say(target), approvals=True, allowed=target.parent
    ) as s:
        client = s.pair_directly("script", DeviceKind.CLIENT)
        device = s.pair_directly("laptop")
        task_id = await s.send(client, "clean up")
        seen = await asked(s, device)
        assert (await s.request("GET", "/approvals", client)).status_code == 403
        answer = reply("approve")
        attempt = await s.request("POST", f"/approvals/{seen['id']}", client, json=answer)
        assert attempt.status_code == 403
        assert str(seen["id"]) not in attempt.text
        assert (await s.request("GET", "/approvals", device)).json()["approvals"] == [seen]
        assert (await s.request("GET", f"/tasks/{task_id}", client)).json()["status"] == "running"
        await s.request("POST", f"/approvals/{seen['id']}", device, json=reply("deny"))
        await s.ended(client, task_id)


async def test_srv_12_asking_without_a_valid_token_is_refused(tmp_path: Path) -> None:
    async with serving(tmp_path / "home", approvals=True) as s:
        assert (await s.request("GET", "/approvals")).status_code == 401
        body = reply("approve")
        assert (
            await s.request("POST", f"/approvals/{UNKNOWN}", "bad", json=body)
        ).status_code == 401


UNKNOWN = "0198a1b2-0000-7000-8000-000000000000"


@settings(max_examples=12, deadline=None)
@given(
    st.sampled_from(list(DeviceKind)),
    st.sampled_from(list(DeviceKind)),
    st.sampled_from(["approve", "deny"]),
)
def test_srv_12_only_a_devices_approve_ever_approves(
    owner: DeviceKind, answerer: DeviceKind, answer: str
) -> None:
    async def go() -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            target = made(home)
            async with serving(
                home / "home", *delete_then_say(target), approvals=True, allowed=target.parent
            ) as s:
                owner_token = s.pair_directly("owner", owner)
                other = s.pair_directly("other", answerer)
                watcher = s.pair_directly("watcher")
                task_id = await s.send(owner_token, "clean up")
                if owner is DeviceKind.CLIENT:
                    await yes_to_start(s, watcher)
                seen = await asked(s, watcher)
                await s.request("POST", f"/approvals/{seen['id']}", other, json=reply(answer))
                if answerer is DeviceKind.CLIENT:
                    assert (await s.request("GET", f"/tasks/{task_id}", watcher)).json()[
                        "status"
                    ] == "running"
                    await s.request("POST", f"/approvals/{seen['id']}", watcher, json=reply("deny"))
                await s.ended(watcher, task_id)
                approved = answered(s, task_id).detail["answer"] == "approved"
                assert approved is (answerer is DeviceKind.DEVICE and answer == "approve")

    asyncio.run(go())


async def test_srv_13_answers_that_are_unknown_or_too_late_change_nothing_and_say_so(
    tmp_path: Path,
) -> None:
    target = made(tmp_path)
    async with serving(
        tmp_path / "home", *delete_then_say(target), approvals=True, allowed=target.parent
    ) as s:
        token = s.pair_directly("laptop")
        task_id = await s.send(token, "clean up")
        seen = await asked(s, token)
        for missing in (UNKNOWN, "not-an-id"):
            gone = await s.request("POST", f"/approvals/{missing}", token, json=reply("approve"))
            assert (gone.status_code, gone.json()) == (404, {"result": "unknown"})
        assert (await s.request("GET", "/approvals", token)).json()["approvals"] == [seen]
        await s.request("POST", f"/approvals/{seen['id']}", token, json=reply("deny"))
        await s.ended(token, task_id)
        late = await s.request("POST", f"/approvals/{seen['id']}", token, json=reply("approve"))
        assert (late.status_code, late.json()) == (
            409,
            {"result": "already_decided", "answered_on": "desktop"},
        )
        assert answered(s, task_id).detail["answer"] == "denied"


@pytest.mark.parametrize(
    "body",
    [
        {"answer": "approve"},
        {"answer": "approve", "channel": "cli"},
        {"answer": "approve", "channel": "api"},
        {"answer": "yes", "channel": "desktop"},
        {"answer": "cancelled", "channel": "desktop"},
        {"answer": "approve", "channel": "desktop", "comment": "a\x1b[2Jb"},
        {"answer": "approve", "channel": "desktop", "comment": 5},
        ["approve"],
    ],
)
async def test_srv_13_an_answer_with_a_bad_channel_or_text_is_refused_and_changes_nothing(
    tmp_path: Path, body: object
) -> None:
    target = made(tmp_path)
    async with serving(
        tmp_path / "home", *delete_then_say(target), approvals=True, allowed=target.parent
    ) as s:
        token = s.pair_directly("laptop")
        task_id = await s.send(token, "clean up")
        seen = await asked(s, token)
        refused = await s.request("POST", f"/approvals/{seen['id']}", token, json=body)
        assert refused.status_code == 400
        assert (await s.request("GET", "/approvals", token)).json()["approvals"] == [seen]
        await s.request("POST", f"/approvals/{seen['id']}", token, json=reply("deny"))
        await s.ended(token, task_id)


async def test_srv_13_a_request_of_a_finished_task_says_it_ended(tmp_path: Path) -> None:
    target = made(tmp_path)
    async with serving(
        tmp_path / "home", *delete_then_say(target), approvals=True, allowed=target.parent
    ) as s:
        token = s.pair_directly("laptop")
        task_id = await s.send(token, "clean up")
        seen = await asked(s, token)
        cancelled = await s.request("POST", f"/tasks/{task_id}/cancel", token)
        assert cancelled.json()["status"] == "cancelled"
        late = await s.request("POST", f"/approvals/{seen['id']}", token, json=reply("approve"))
        assert (late.status_code, late.json()) == (409, {"result": "ended"})


async def test_srv_14_with_no_answer_in_time_the_request_is_denied_and_audited(
    tmp_path: Path,
) -> None:
    target = made(tmp_path)
    options = {"approval_timeout_secs": 0.05}
    async with serving(
        tmp_path / "home",
        *delete_then_say(target),
        approvals=True,
        allowed=target.parent,
        options=options,
    ) as s:
        token = s.pair_directly("laptop")
        task_id = await s.send(token, "clean up")
        body = await s.ended(token, task_id)
        event = answered(s, task_id)
        assert (event.outcome, event.detail["answer"]) == ("denied", "denied")
        assert event.detail["reason"] == "no answer in time"
        assert (await s.request("GET", "/approvals", token)).json()["approvals"] == []
        assert body["status"] == "succeeded"
        assert target.exists()


async def test_srv_15_cancelling_a_task_ends_its_requests_and_audits_the_device(
    tmp_path: Path,
) -> None:
    target = made(tmp_path)
    async with serving(
        tmp_path / "home", *delete_then_say(target), approvals=True, allowed=target.parent
    ) as s:
        phone = s.pair_directly("my-phone")
        task_id = await s.send(phone, "clean up")
        seen = await asked(s, phone)
        await s.request("POST", f"/tasks/{task_id}/cancel", phone)
        assert (await s.request("GET", "/approvals", phone)).json()["approvals"] == []
        late = await s.request("POST", f"/approvals/{seen['id']}", phone, json=reply("approve"))
        assert late.json() == {"result": "ended"}
        events = s.runtime.audit.for_task(TaskId.parse(task_id))
        cancel = next(e for e in events if e.kind == "task_cancelled")
        assert (cancel.actor.kind, cancel.actor.name) == ("device", "my-phone")
        assert target.exists()


async def test_srv_10_a_known_key_in_a_command_is_not_listed_but_the_rest_is(
    tmp_path: Path,
) -> None:
    target = tmp_path / "work" / f"{KEY}.txt"
    target.parent.mkdir()
    target.write_text("x")
    async with serving(
        tmp_path / "home", *delete_then_say(target), approvals=True, allowed=target.parent
    ) as s:
        token = s.pair_directly("laptop")
        task_id = await s.send(token, "clean up")
        await asked(s, token)
        listed = (await s.request("GET", "/approvals", token)).text
        assert KEY not in listed
        assert ".txt" in listed
        seen = await asked(s, token)
        await s.request("POST", f"/approvals/{seen['id']}", token, json=reply("deny"))
        await s.ended(token, task_id)


async def test_set_10_a_device_can_still_answer_a_tool_request_that_shares_its_name(
    tmp_path: Path,
) -> None:
    target = made(tmp_path)
    async with serving(
        tmp_path / "home", *delete_then_say(target), approvals=True, allowed=target.parent
    ) as s:
        main = s.pair_directly("main")  # the agent that asks is also called "main"
        task_id = await s.send(main, "clean up")
        seen = await asked(s, main)
        assert seen["tool"] == "delete_file"
        answer = await s.request("POST", f"/approvals/{seen['id']}", main, json=reply("approve"))
        assert (answer.status_code, answer.json()) == (200, {"result": "accepted"})
        assert (await s.ended(main, task_id))["reply"] == "all done"
