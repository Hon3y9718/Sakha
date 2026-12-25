"""Acceptance tests for tasks over the API (docs/PLAN.md, SRV 1, 6 to 10)."""

import asyncio
import tempfile
from pathlib import Path
from uuid import UUID

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.cli.runtime import Runtime
from agentos.core.approval import Approver
from agentos.core.audit import Actor
from agentos.core.devices import DeviceKind
from agentos.core.ids import TaskId
from agentos.core.reporter import Reporter
from agentos.core.task import (
    MAX_INPUT_BYTES,
    Channel,
    FromOrder,
    Origin,
    Sender,
    Task,
    TaskStatus,
    UserCommand,
)
from agentos.core.time import Timestamp
from agentos.server.tasks import can_see
from tests.server.harness import HANG, KEY, serving, yes_to_start
from tests.support.approval import ScriptedApprover
from tests.support.clock import FixedClock
from tests.support.logs import capturing, data
from tests.support.model import says

pytestmark = pytest.mark.anyio

UNKNOWN = "0198a1b2-0000-7000-8000-000000000000"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def test_srv_7_a_task_starts_in_the_background_and_its_result_can_be_read(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("all done")) as server:
        token = server.pair_directly("laptop")
        task_id = await server.send(token, "do the thing")
        body = await server.ended(token, task_id)
        assert (body["status"], body["reply"], body["input"]) == (
            "succeeded",
            "all done",
            "do the thing",
        )
        assert (body["id"], body["channel"]) == (task_id, "api")
        assert isinstance(body["finished_at"], int)
        listed = (await server.request("GET", "/tasks", token)).json()["tasks"]
        assert [t["id"] for t in listed] == [task_id]


async def test_srv_7_the_id_comes_back_at_once_and_a_running_task_can_be_cancelled(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG) as server:
        token = server.pair_directly("laptop")
        task_id = await server.send(token, "wait forever")
        running = (await server.request("GET", f"/tasks/{task_id}", token)).json()
        assert running["status"] == "running"
        cancelled = await server.request("POST", f"/tasks/{task_id}/cancel", token)
        assert (cancelled.status_code, cancelled.json()["status"]) == (200, "cancelled")
        assert (await server.ended(token, task_id))["status"] == "cancelled"
        again = await server.request("POST", f"/tasks/{task_id}/cancel", token)
        assert again.status_code == 409


async def test_srv_7_a_failed_task_says_why(tmp_path: Path) -> None:
    async with serving(tmp_path) as server:  # the model has no reply, so the run fails
        token = server.pair_directly("laptop")
        task_id = await server.send(token, "go")
        body = await server.ended(token, task_id)
        assert (body["status"], body["id"]) == ("failed", task_id)
        assert body["reason"]


async def test_srv_7_the_task_records_who_sent_it_and_that_name_is_the_actor_of_the_api_actions(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG) as server:
        token = server.pair_directly("robot", DeviceKind.CLIENT)
        task_id = await server.send(token, "hi")
        await server.request("POST", f"/tasks/{task_id}/cancel", token)
        stored = server.runtime.tasks.get(server.runtime.user, TaskId.parse(task_id))
        assert stored is not None
        assert stored.origin == UserCommand(Channel.API, Sender("robot", DeviceKind.CLIENT))
        events = server.runtime.audit.for_task(stored.id)
        by_api = [e.kind for e in events if e.actor == Actor("client", "robot")]
        assert by_api == ["task_submitted", "task_cancelled"]
        view = (await server.request("GET", f"/tasks/{task_id}", token)).json()
        assert view["sender"] == {"name": "robot", "kind": "client"}


async def test_srv_8_a_client_sees_and_cancels_only_its_own_tasks_and_a_device_sees_all(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, HANG, HANG, approvals=True) as server:
        alice = server.pair_directly("alice", DeviceKind.CLIENT)
        bob = server.pair_directly("bob", DeviceKind.CLIENT)
        phone = server.pair_directly("phone", DeviceKind.DEVICE)
        mine = await server.send(alice, "mine")
        theirs = await server.send(bob, "theirs")
        await yes_to_start(server, phone)
        await yes_to_start(server, phone)
        chat = asyncio.create_task(
            server.runtime.run_task("typed in the chat", approver=ScriptedApprover())
        )
        await asyncio.sleep(0.05)
        [typed] = [
            t
            for t in server.runtime.tasks.recent(server.runtime.user, 10)
            if t.origin.sender is None
        ]

        async def ids(token: str) -> set[str]:
            body = (await server.request("GET", "/tasks", token)).json()
            return {t["id"] for t in body["tasks"]}

        assert await ids(alice) == {mine}
        assert await ids(bob) == {theirs}
        assert await ids(phone) == {mine, theirs, str(typed.id)}
        unknown = await server.request("GET", f"/tasks/{UNKNOWN}", alice)
        for other in (theirs, str(typed.id)):  # another's task and a chat task look unknown
            seen = await server.request("GET", f"/tasks/{other}", alice)
            assert (seen.status_code, seen.content) == (unknown.status_code, unknown.content)
            tried = await server.request("POST", f"/tasks/{other}/cancel", alice)
            assert (tried.status_code, tried.content) == (404, unknown.content)
        assert (await server.request("GET", f"/tasks/{theirs}", phone)).status_code == 200
        assert (await server.request("POST", f"/tasks/{theirs}/cancel", alice)).status_code == 404
        assert (await server.request("POST", f"/tasks/{mine}/cancel", alice)).status_code == 200
        assert (await server.request("POST", f"/tasks/{theirs}/cancel", phone)).status_code == 200
        chat.cancel()
        await asyncio.wait({chat})


@settings(max_examples=60)
@given(
    st.sampled_from(["a", "b", "c"]),
    st.sampled_from(list(DeviceKind)),
    st.one_of(
        st.none(),
        st.builds(Sender, st.sampled_from(["a", "b", "c"]), st.sampled_from(list(DeviceKind))),
    ),
)
def test_srv_8_a_device_sees_every_task_and_a_client_only_the_ones_it_sent(
    name: str, kind: DeviceKind, sender: Sender | None
) -> None:
    origin = UserCommand(Channel.API if sender else Channel.CLI, sender)
    expected = kind is DeviceKind.DEVICE or (sender is not None and sender == Sender(name, kind))
    assert can_see(Sender(name, kind), origin) is expected


async def test_sched_6_a_device_sees_an_order_run_as_an_order_and_a_client_never_sees_it(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as server:
        client = server.pair_directly("robot", DeviceKind.CLIENT)
        phone = server.pair_directly("phone", DeviceKind.DEVICE)
        origin = FromOrder(UUID(UNKNOWN), "morning")
        run = Task.new(server.runtime.user, origin, "summarise", FixedClock(Timestamp(1)))
        server.runtime.tasks.insert(run)
        seen = (await server.request("GET", f"/tasks/{run.id}", phone)).json()
        assert (seen["channel"], seen["sender"]) == ("order", None)
        hidden = await server.request("GET", f"/tasks/{run.id}", client)
        assert hidden.status_code == 404


async def test_srv_9_a_body_over_the_limit_is_refused_after_the_token_is_checked(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, max_body=1000) as server:
        token = server.pair_directly("laptop")
        big = b'{"text": "' + b"a" * 1500 + b'"}'
        assert (await server.request("POST", "/tasks", token, content=big)).status_code == 413
        small = await server.request("POST", "/tasks", token, json={"text": "a" * 500})
        assert small.status_code == 202


async def test_srv_9_at_most_the_allowed_number_of_tasks_run_and_the_next_is_told_busy(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, HANG, says("later"), max_running=2) as server:
        token = server.pair_directly("laptop")
        first = await server.send(token, "one")
        second = await server.send(token, "two")
        busy = await server.request("POST", "/tasks", token, json={"text": "three"})
        assert busy.status_code == 503
        assert "busy" in busy.text
        assert len(server.runtime.tasks.recent(server.runtime.user, 10)) == 2  # never queued
        await server.request("POST", f"/tasks/{first}/cancel", token)
        third = await server.send(token, "three")
        assert (await server.ended(token, third))["status"] == "succeeded"
        await server.request("POST", f"/tasks/{second}/cancel", token)


@pytest.mark.parametrize(
    "body",
    [
        {"text": "colour \x1b[31m red"},
        {"text": "hidden ‮ text"},
        {"text": "nul \x00"},
        {"text": ""},
        {"text": "   "},
        {"text": 5},
        {},
    ],
)
async def test_srv_6_text_with_control_characters_or_no_text_is_refused_and_starts_nothing(
    tmp_path: Path, body: dict[str, object]
) -> None:
    async with serving(tmp_path, says("x")) as server:
        token = server.pair_directly("laptop")
        response = await server.request("POST", "/tasks", token, json=body)
        assert response.status_code == 400
        assert server.runtime.tasks.recent(server.runtime.user, 10) == []


async def test_srv_6_a_task_may_have_several_lines(tmp_path: Path) -> None:
    async with serving(tmp_path, says("ok")) as server:
        token = server.pair_directly("laptop")
        assert (await server.send(token, "line one\n\tline two")) is not None


async def test_srv_7_a_text_over_the_task_size_limit_is_refused(tmp_path: Path) -> None:
    async with serving(tmp_path, max_body=1_000_000) as server:
        token = server.pair_directly("laptop")
        response = await server.request("POST", "/tasks", token, json={"text": "a" * 200_000})
        assert response.status_code == 413


async def test_srv_10_a_key_never_comes_back_in_what_the_api_says_about_a_task(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says(f"your key is {KEY}")) as server:
        token = server.pair_directly("laptop")
        task_id = await server.send(token, f"use {KEY} please")
        await server.ended(token, task_id)
        await server.request("GET", "/tasks", token)
        assert not any(KEY in seen for seen in server.seen)
        assert "[REDACTED]" in server.seen[-2]


async def test_srv_7_a_malformed_task_id_is_the_same_not_found(tmp_path: Path) -> None:
    async with serving(tmp_path) as server:
        token = server.pair_directly("laptop")
        for url in (f"/tasks/{UNKNOWN}", "/tasks/not-an-id"):
            assert (await server.request("GET", url, token)).status_code == 404
            assert (await server.request("POST", f"{url}/cancel", token)).status_code == 404


async def test_srv_1_nothing_starts_unless_a_request_asks_for_it(tmp_path: Path) -> None:
    async with serving(tmp_path, says("x")) as server:
        token = server.pair_directly("laptop")
        await server.request("GET", "/tasks", token)
        await server.request("GET", f"/tasks/{UNKNOWN}", token)
        await server.request("POST", "/tasks", token, content=b"junk")
        assert server.runtime.tasks.recent(server.runtime.user, 10) == []


@settings(max_examples=10, deadline=None)
@given(st.lists(st.sampled_from(["a", "b"]), min_size=1, max_size=4))
def test_srv_8_each_client_lists_exactly_the_tasks_it_sent(senders: list[str]) -> None:
    async def go() -> None:
        with tempfile.TemporaryDirectory() as folder:
            replies = [says("ok")] * len(senders)
            async with serving(Path(folder), *replies) as server:
                tokens = {n: server.pair_directly(n, DeviceKind.CLIENT) for n in "ab"}
                sent: dict[str, set[str]] = {"a": set(), "b": set()}
                for name in senders:
                    sent[name].add(await server.send(tokens[name], "hi"))
                for name, token in tokens.items():
                    body = (await server.request("GET", "/tasks", token)).json()
                    assert {t["id"] for t in body["tasks"]} == sent[name]

    asyncio.run(go())


class SpyRunner:
    """Passes each task to the real runtime and notes who the approver was."""

    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        self.approvers: list[Approver] = []

    async def run_task(
        self, text: str, *, approver: Approver, reporter: Reporter, origin: Origin
    ) -> tuple[Task, TaskStatus]:
        self.approvers.append(approver)
        return await self.runtime.run_task(
            text, approver=approver, reporter=reporter, origin=origin
        )


async def test_srv_1_a_task_gets_the_servers_approver_so_risky_steps_ask_the_user(
    tmp_path: Path,
) -> None:
    mine = ScriptedApprover()
    spies: list[SpyRunner] = []

    def wrap(runtime: Runtime) -> SpyRunner:
        spies.append(SpyRunner(runtime))
        return spies[0]

    async with serving(tmp_path, says("ok"), wrap=wrap, approver=mine) as server:
        token = server.pair_directly("laptop")
        await server.ended(token, await server.send(token, "hi"))
    assert spies[0].approvers == [mine]


class BrokenRunner:
    """A runner that cannot even record the task."""

    async def run_task(
        self, text: str, *, approver: Approver, reporter: Reporter, origin: Origin
    ) -> tuple[Task, TaskStatus]:
        raise OSError("disk full: /secret/path")


async def test_srv_7_a_task_that_cannot_be_started_is_an_error_not_a_hang_and_is_logged(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, wrap=lambda _runtime: BrokenRunner()) as server:
        token = server.pair_directly("laptop")
        with capturing() as logs:
            response = await server.request("POST", "/tasks", token, json={"text": "go"})
        assert response.status_code == 500
        assert "/secret/path" not in response.text
        assert [data(r) for r in logs.named("task_error")] == [{"error": "OSError"}]


async def test_srv_9_a_task_text_of_exactly_the_limit_is_taken_and_one_byte_more_is_not(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("ok"), max_body=MAX_INPUT_BYTES + 100) as server:
        token = server.pair_directly("laptop")
        text = "a" * (MAX_INPUT_BYTES + 1)
        over = await server.request("POST", "/tasks", token, json={"text": text})
        assert over.status_code == 413
        await server.send(token, "a" * MAX_INPUT_BYTES)


async def test_srv_7_each_route_answers_only_its_own_methods(tmp_path: Path) -> None:
    async with serving(tmp_path) as server:
        token = server.pair_directly("laptop")
        for method, url in [
            ("PUT", "/tasks"),
            ("DELETE", f"/tasks/{UNKNOWN}"),
            ("GET", f"/tasks/{UNKNOWN}/cancel"),
            ("GET", "/pair"),
        ]:
            assert (await server.request(method, url, token)).status_code == 405


async def test_srv_7_submitting_and_cancelling_are_audited_with_no_task_text(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG) as server:
        token = server.pair_directly("laptop")
        task_id = await server.send(token, "private words")
        await server.request("POST", f"/tasks/{task_id}/cancel", token)
        events = server.runtime.audit.for_task(TaskId.parse(task_id))
        api = [e for e in events if e.actor == Actor("device", "laptop")]
        assert [(e.kind, e.detail, e.outcome) for e in api] == [
            ("task_submitted", {}, "ok"),
            ("task_cancelled", {}, "ok"),
        ]
