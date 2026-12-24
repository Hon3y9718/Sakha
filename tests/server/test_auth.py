"""Acceptance tests for the API's token check and pairing (docs/PLAN.md, SRV 3, 5, 6)."""

import asyncio
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.core.audit import Actor
from agentos.core.devices import DeviceKind
from agentos.core.ids import TaskId
from agentos.server.auth import PAIRING_BODY_LIMIT
from tests.server.harness import HANG, Server, serving
from tests.support.logs import capturing, data
from tests.support.model import says

pytestmark = pytest.mark.anyio

MINUTE = 60_000


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def test_srv_3_a_request_without_a_valid_token_is_refused_with_no_detail(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as server:
        good = server.pair_directly("laptop")
        for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": f"Basic {good}"}):
            response = await server.request("GET", "/tasks", headers=headers)
            assert (response.status_code, response.content) == (401, b"")
        assert (await server.request("GET", "/tasks", good)).status_code == 200


async def test_srv_3_every_route_but_pairing_needs_a_token(tmp_path: Path) -> None:
    async with serving(tmp_path) as server:
        for method, url in [
            ("GET", "/tasks"),
            ("POST", "/tasks"),
            ("GET", "/tasks/0198a1b2-0000-7000-8000-000000000000"),
            ("POST", "/tasks/0198a1b2-0000-7000-8000-000000000000/cancel"),
        ]:
            assert (await server.request(method, url)).status_code == 401


async def test_srv_3_a_big_body_is_not_read_before_the_token_is_checked(tmp_path: Path) -> None:
    async with serving(tmp_path, max_body=1_000_000) as server:
        token = server.pair_directly("laptop")
        big = b'{"text": "' + b"a" * 50_000 + b'"}'
        # Refused for the token, not for its size: the body was never looked at.
        assert (await server.request("POST", "/tasks", content=big)).status_code == 401
        assert (await server.request("POST", "/tasks", "wrong", content=big)).status_code == 401
        assert (await server.request("POST", "/tasks", token, content=big)).status_code == 202


async def test_srv_4_a_revoked_token_fails_on_its_next_request(tmp_path: Path) -> None:
    async with serving(tmp_path) as server:
        token = server.pair_directly("laptop")
        assert (await server.request("GET", "/tasks", token)).status_code == 200
        assert server.devices.revoke("laptop")
        assert (await server.request("GET", "/tasks", token)).status_code == 401


def run_with_server(check: Callable[[Server], Awaitable[None]]) -> None:
    async def go() -> None:
        with tempfile.TemporaryDirectory() as folder:
            async with serving(Path(folder)) as server:
                await check(server)

    asyncio.run(go())


@settings(max_examples=25, deadline=None)
@given(st.text(max_size=80).filter(lambda t: t.isascii() and t.isprintable()))
def test_srv_3_any_token_but_a_live_one_is_refused_and_a_revoked_one_too(guess: str) -> None:
    async def check(server: Server) -> None:
        live = server.pair_directly("live")
        gone = server.pair_directly("gone")
        server.devices.revoke("gone")
        for n, token in enumerate((guess, gone)):
            if token == live:
                continue
            address = f"10.1.0.{n}"
            response = await server.request("GET", "/tasks", token, address=address)
            assert (response.status_code, response.content) == (401, b"")
        assert (await server.request("GET", "/tasks", live)).status_code == 200

    run_with_server(check)


async def test_srv_5_repeated_wrong_tokens_slow_then_refuse_an_address_for_a_while(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as server:
        token = server.pair_directly("laptop")
        codes = [(await server.request("GET", "/tasks", "bad")).status_code for _ in range(10)]
        assert codes == [401] * 10
        assert server.sleeps == [0.25, 0.5, 1.0, 2.0, 4.0, 5.0, 5.0]  # slowed more each time
        refused = await server.request("GET", "/tasks", token)  # even the right token
        assert refused.status_code == 429
        assert refused.headers["Retry-After"] == "900"
        elsewhere = await server.request("GET", "/tasks", token, address="10.0.0.99")
        assert elsewhere.status_code == 200
        server.clock.advance(16 * MINUTE)
        assert (await server.request("GET", "/tasks", token)).status_code == 200


async def test_srv_5_a_failure_is_logged_with_the_address_and_never_the_token(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as server:
        with capturing() as logs:
            await server.request("GET", "/tasks", "secret-guess-123", address="10.9.8.7")
        [record] = logs.named("auth_failed")
        assert data(record) == {"address": "10.9.8.7"}
        assert "secret-guess-123" not in repr(logs.records[0].__dict__)


async def test_srv_2_a_pairing_code_gives_a_token_once_and_the_token_works(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as server:
        code = server.devices.create_pairing_code("phone", DeviceKind.DEVICE)
        paired = await server.request("POST", "/pair", json={"code": code})
        assert paired.status_code == 200
        body = paired.json()
        assert (body["name"], body["kind"]) == ("phone", "device")
        assert paired.headers["Cache-Control"] == "no-store"
        assert (await server.request("GET", "/tasks", body["token"])).status_code == 200
        again = await server.request("POST", "/pair", json={"code": code})
        assert again.status_code == 401


async def test_srv_2_wrong_used_and_expired_codes_are_all_the_same_refusal(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as server:
        used = server.devices.create_pairing_code("a", DeviceKind.DEVICE)
        await server.request("POST", "/pair", json={"code": used})
        old = server.devices.create_pairing_code("b", DeviceKind.DEVICE)
        server.clock.advance(11 * MINUTE)
        replies = [
            await server.request("POST", "/pair", json={"code": code})
            for code in ("WRONG123", used, old)
        ]
        assert {(r.status_code, r.content) for r in replies} == {(401, b"")}


async def test_srv_2_pairing_a_name_that_is_taken_is_refused_and_keeps_the_code(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as server:
        code = server.devices.create_pairing_code("phone", DeviceKind.DEVICE)
        server.pair_directly("phone")  # another device took the name meanwhile
        response = await server.request("POST", "/pair", json={"code": code})
        assert response.status_code == 409
        assert "token" not in response.text


async def test_srv_5_wrong_codes_count_against_the_same_limit_as_wrong_tokens(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as server:
        with capturing() as logs:
            for _ in range(10):
                await server.request("POST", "/pair", json={"code": "WRONG123"})
        assert len(logs.named("pairing_failed")) == 10
        code = server.devices.create_pairing_code("phone", DeviceKind.DEVICE)
        assert (await server.request("POST", "/pair", json={"code": code})).status_code == 429
        token = server.pair_directly("laptop")
        assert (await server.request("GET", "/tasks", token)).status_code == 429


async def test_srv_3_pairing_reads_only_a_small_body(tmp_path: Path) -> None:
    async with serving(tmp_path, max_body=1_000_000) as server:
        head, tail = b'{"code": "', b'"}'
        fits = head + b"A" * (PAIRING_BODY_LIMIT - len(head) - len(tail)) + tail
        assert len(fits) == PAIRING_BODY_LIMIT
        assert (await server.request("POST", "/pair", content=fits)).status_code == 401
        over = await server.request("POST", "/pair", content=fits + b" ")
        assert over.status_code == 413


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"code": 5}', b"{}"])
async def test_srv_2_a_malformed_pairing_request_is_refused(tmp_path: Path, body: bytes) -> None:
    async with serving(tmp_path) as server:
        response = await server.request("POST", "/pair", content=body)
        assert response.status_code == 400


async def test_srv_4_pairing_is_audited_with_who_and_kind_and_never_the_code_or_token(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as server:
        code = server.devices.create_pairing_code("robot", DeviceKind.CLIENT)
        response = await server.request("POST", "/pair", json={"code": code})
        token = response.json()["token"]
        other = server.devices.create_pairing_code("phone", DeviceKind.DEVICE)
        await server.request("POST", "/pair", json={"code": other})
        events = [e for e in server.runtime.audit.without_task() if e.kind == "device_paired"]
        [event, phone] = events
        assert (event.actor, event.detail) == (Actor("client", "robot"), {"kind": "client"})
        assert (phone.actor, phone.detail) == (Actor("device", "phone"), {"kind": "device"})
        text = repr(event)
        assert code not in text
        assert token not in text


async def test_srv_5_a_token_never_reaches_a_log_the_audit_log_a_task_or_a_response(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("done"), HANG) as server:
        code = server.devices.create_pairing_code("phone", DeviceKind.DEVICE)
        paired = await server.request("POST", "/pair", json={"code": code})
        token = paired.json()["token"]
        with capturing() as logs:
            await server.request("GET", "/tasks", "x" + token)
            task_id = await server.send(token, "hello")
            await server.ended(token, task_id)
            hanging = await server.send(token, "wait")
            await server.request("POST", f"/tasks/{hanging}/cancel", token)
            await server.request("GET", "/tasks", token)
        assert not any(token in repr(r.__dict__) for r in logs.records)
        assert not any(token in seen for seen in server.seen)
        audit = server.runtime.audit
        for event in audit.without_task() + audit.for_task(TaskId.parse(task_id)):
            assert token not in repr(event)
        for database in Path(server.home).glob("*.db"):
            assert code.encode() not in database.read_bytes()
            assert token.encode() not in database.read_bytes()
