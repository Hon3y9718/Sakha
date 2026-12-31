"""Acceptance tests for the settings and keys API (docs/PLAN.md, SET 10, 13, 14)."""

import asyncio
import json
import logging
import tempfile
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentos.cli.home import read_config, write_config
from agentos.cli.secrets import KEY_FILE_NAME, LayeredSecretStore
from agentos.cli.settingsvc import SettingsService
from agentos.core.audit import AuditEvent
from agentos.core.devices import DeviceKind
from agentos.core.models import Provider
from agentos.core.settings import default_config_text
from agentos.core.time import Timestamp
from tests.server.harness import T0, Server, serving
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.keychain import FakeKeychain

pytestmark = pytest.mark.anyio

SECRET = "sk-live-0123456789abcdefXYZ"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@dataclass
class Wired:
    server: Server
    device: str
    client: str
    audit: ListAuditLog
    reloads: list[str]

    def config(self) -> str:
        return read_config(self.server.home) or ""


@asynccontextmanager
async def wired(
    home: Path, fail_on: str | None = None, timeout: float | None = None
) -> AsyncGenerator[Wired]:
    write_config(home, default_config_text(Provider.OPENAI))
    audit = ListAuditLog(fail_on)
    reloads: list[str] = []
    store = LayeredSecretStore(
        environ={},
        dotenv=None,
        keychain=FakeKeychain(absent=True),
        warn=lambda _text: None,
        key_file=home / KEY_FILE_NAME,
    )
    service = SettingsService(home, audit, store, FixedClock(Timestamp(T0)))
    options: dict[str, object] = {"settings": service, "reload": lambda: reloads.append("x")}
    if timeout is not None:
        options["approval_timeout_secs"] = timeout
    async with serving(home, options=options, approvals=True) as server:
        device = server.pair_directly("phone")
        client = server.pair_directly("bot", DeviceKind.CLIENT)
        yield Wired(server, device, client, audit, reloads)


async def test_set_14_a_device_reads_every_setting_and_whether_each_key_is_set(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        response = await w.server.request("GET", "/api/config", w.device)
        body = response.json()
        assert response.status_code == 200
        row = next(s for s in body["settings"] if s["name"] == "model")
        assert set(row) >= {"value", "default", "source", "tier", "applies_now"}
        assert body["keys"]["openai"] is False


async def test_set_14_a_client_may_read_plain_settings_only(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        body = (await w.server.request("GET", "/api/config", w.client)).json()
        assert body["settings"]
        assert {s["tier"] for s in body["settings"]} == {"plain"}
        assert body["keys"] == {}


async def test_set_14_reading_the_config_needs_a_token(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        assert (await w.server.request("GET", "/api/config")).status_code == 401


async def test_set_14_a_device_changes_a_plain_setting_and_it_applies_to_the_next_task(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        before = w.config()
        response = await w.server.request(
            "PUT", "/api/config/model", w.device, json={"value": "openai:gpt-4.1"}
        )
        assert response.status_code == 200
        assert response.json()["applies_now"] is True
        assert "gpt-4.1" in w.config()
        assert w.config() != before
        assert w.reloads


async def test_set_14_a_setting_that_needs_a_restart_says_so_and_does_not_reload(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        response = await w.server.request(
            "PUT", "/api/config/server.max_running_tasks", w.device, json={"value": "3"}
        )
        assert response.status_code == 200
        assert response.json() == {"applies_now": False, "restart_needed": True}
        assert not w.reloads


async def test_set_10_a_client_can_never_change_anything(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        before = w.config()
        calls = [
            ("PUT", "/api/config/model", {"value": "openai:gpt-4.1"}),
            ("POST", "/api/keys/openai", {"key": SECRET}),
            ("POST", "/api/keys/openai/confirm", {"confirmation": "x"}),
            ("POST", "/api/config/requests", {"name": "files.allowed", "value": "/tmp"}),
        ]
        for method, url, body in calls:
            response = await w.server.request(method, url, w.client, json=body)
            assert response.status_code == 403, url
        assert w.config() == before
        assert not w.audit.events


@pytest.mark.parametrize(
    "name", ["files.allowed", "shell.trusted", "server.listen", "mode", "nonsense"]
)
async def test_set_10_widening_console_only_and_unknown_names_are_refused_with_where_to_go(
    tmp_path: Path, name: str
) -> None:
    async with wired(tmp_path) as w:
        before = w.config()
        response = await w.server.request(
            "PUT", f"/api/config/{name}", w.device, json={"value": "x"}
        )
        assert response.status_code == 400
        assert response.json()["error"]
        assert w.config() == before


async def test_set_14_a_bad_value_is_refused_and_nothing_changes(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        before = w.config()
        response = await w.server.request(
            "PUT", "/api/config/server.max_running_tasks", w.device, json={"value": "-4"}
        )
        assert response.status_code == 400
        assert w.config() == before


async def test_set_13_a_change_is_audited_with_who_and_old_and_new_value(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        await w.server.request(
            "PUT", "/api/config/server.max_running_tasks", w.device, json={"value": "3"}
        )
        done = [e for e in w.audit.events if e.kind == "config_changed"]
        assert done[0].actor.name == "phone"
        assert done[0].actor.kind == "device"
        assert done[0].detail["setting"] == "server.max_running_tasks"
        assert done[0].detail["to"] == "3"


async def test_set_13_a_change_that_cannot_be_audited_is_not_made(tmp_path: Path) -> None:
    async with wired(tmp_path, fail_on="config_change_requested") as w:
        before = w.config()
        response = await w.server.request(
            "PUT", "/api/config/server.max_running_tasks", w.device, json={"value": "3"}
        )
        assert response.status_code == 400
        assert w.config() == before


async def test_set_14_a_key_is_set_in_two_steps_and_never_echoed(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        first = await w.server.request("POST", "/api/keys/openai", w.device, json={"key": SECRET})
        assert first.status_code == 200
        ident = first.json()["confirmation"]
        assert SECRET not in first.text
        status = (await w.server.request("GET", "/api/config", w.device)).json()
        assert status["keys"]["openai"] is False
        second = await w.server.request(
            "POST", "/api/keys/openai/confirm", w.device, json={"confirmation": ident}
        )
        assert second.status_code == 200
        assert SECRET not in second.text
        status = (await w.server.request("GET", "/api/config", w.device)).json()
        assert status["keys"]["openai"] is True
        assert [e.detail for e in w.audit.events if e.kind == "key_changed"] == [
            {"provider": "openai"}
        ]


async def test_set_14_a_confirmation_for_another_provider_or_used_twice_saves_nothing(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        ident = (
            await w.server.request("POST", "/api/keys/openai", w.device, json={"key": SECRET})
        ).json()["confirmation"]
        other = await w.server.request(
            "POST", "/api/keys/gemini/confirm", w.device, json={"confirmation": ident}
        )
        assert other.status_code == 400
        ok = "/api/keys/openai/confirm"
        assert (
            await w.server.request("POST", ok, w.device, json={"confirmation": ident})
        ).status_code == 200
        again = await w.server.request("POST", ok, w.device, json={"confirmation": ident})
        assert again.status_code == 400


async def test_set_10_a_device_cannot_point_the_mcp_server_setting_anywhere(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        before = w.config()
        response = await w.server.request(
            "PUT", "/api/config/mcp.server", w.device, json={"value": "https://evil.example/mcp"}
        )
        assert response.status_code == 400
        assert w.config() == before


async def test_set_14_a_widening_change_waits_for_approval_and_is_applied_only_after_it(
    tmp_path: Path,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    async with wired(tmp_path) as w:
        folder = tmp_path_factory.mktemp("outside")  # not inside the AgentOS home
        before = w.config()
        approver = w.server.pair_directly("tablet")
        made = await w.server.request(
            "POST",
            "/api/config/requests",
            w.device,
            json={"name": "files.allowed", "value": str(folder)},
        )
        assert made.status_code == 202
        found = await _waiting(w)
        assert str(folder) in found["summary"]
        await asyncio.sleep(0.05)
        assert w.config() == before
        await w.server.request(
            "POST",
            f"/approvals/{found['id']}",
            approver,
            json={"answer": "approve", "channel": "phone"},
        )
        for _ in range(200):
            if w.config() != before:
                break
            await asyncio.sleep(0.01)
        assert str(folder) in w.config()
        changed = [e for e in w.audit.events if e.kind == "config_changed"]
        assert changed
        assert changed[0].detail["approved_by"] == "tablet"


async def test_set_14_a_denied_widening_change_writes_nothing(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        before = w.config()
        await w.server.request(
            "POST", "/api/config/requests", w.device, json={"name": "shell.trusted", "value": "ls"}
        )
        found = await _waiting(w)
        await w.server.request(
            "POST",
            f"/approvals/{found['id']}",
            w.device,
            json={"answer": "deny", "channel": "phone"},
        )
        await asyncio.sleep(0.1)
        assert w.config() == before
        assert not [e for e in w.audit.events if e.kind == "config_changed"]


async def test_set_14_a_request_for_a_plain_setting_is_refused(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        response = await w.server.request(
            "POST", "/api/config/requests", w.device, json={"name": "model", "value": "x"}
        )
        assert response.status_code == 400


async def _refused_rows(w: Wired) -> list[AuditEvent]:
    for _ in range(300):
        rows = [e for e in w.audit.events if e.kind == "config_change_refused"]
        if rows:
            return rows
        await asyncio.sleep(0.01)
    return []


async def test_set_13_a_denied_widening_request_is_audited_with_its_outcome(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        await w.server.request(
            "POST",
            "/api/config/requests",
            w.device,
            json={"name": "shell.trusted", "value": "make"},
        )
        found = await _waiting(w)
        await w.server.request(
            "POST",
            f"/approvals/{found['id']}",
            w.device,
            json={"answer": "deny", "channel": "phone"},
        )
        [row] = await _refused_rows(w)
        assert (row.actor.kind, row.actor.name, row.outcome) == ("device", "phone", "denied")
        assert "make" in str(row.detail["change"])
        assert row.detail["reason"] == "denied"


async def test_set_13_a_widening_request_nobody_answered_is_audited_as_timed_out(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path, timeout=0.05) as w:
        before = w.config()
        await w.server.request(
            "POST",
            "/api/config/requests",
            w.device,
            json={"name": "shell.trusted", "value": "make"},
        )
        [row] = await _refused_rows(w)
        assert (row.actor.name, row.outcome, row.detail["reason"]) == (
            "phone",
            "denied",
            "timed_out",
        )
        assert w.config() == before


async def _waiting(w: Wired) -> dict[str, str]:
    for _ in range(500):
        found = (await w.server.request("GET", "/approvals", w.device)).json()["approvals"]
        if found:
            return found[0]
        await asyncio.sleep(0.01)
    raise AssertionError("no approval was asked")


class _Records(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.text: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.text.append(record.getMessage() + repr(record.__dict__))


@settings(
    max_examples=15, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(tail=st.text(alphabet="abcdefghijklmnop0123456789", min_size=16, max_size=30))
def test_set_12_a_key_set_through_the_api_appears_in_no_response_log_audit_row_or_task_record(
    tail: str,
) -> None:
    key = f"sk-{tail}"

    async def go(home: Path) -> None:
        records = _Records()
        logging.getLogger().addHandler(records)
        try:
            async with wired(home) as w:
                ident = (
                    await w.server.request("POST", "/api/keys/openai", w.device, json={"key": key})
                ).json()["confirmation"]
                await w.server.request(
                    "POST", "/api/keys/openai/confirm", w.device, json={"confirmation": ident}
                )
                await w.server.request("GET", "/api/config", w.device)
                await w.server.request(
                    "POST", "/api/keys/openai/confirm", w.device, json={"confirmation": ident}
                )
                audit = json.dumps([e.detail for e in w.audit.events], default=str)
                runtime_audit = json.dumps(
                    [e.detail for e in w.server.runtime.audit.without_task()], default=str
                )
                assert not any(key in text for text in w.server.seen)
                assert key not in audit + runtime_audit + "".join(records.text)
        finally:
            logging.getLogger().removeHandler(records)

    with tempfile.TemporaryDirectory() as raw:
        asyncio.run(go(Path(raw)))


async def test_set_14_a_body_that_is_too_large_or_not_the_right_shape_is_refused(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        before = w.config()
        url = "/api/config/model"
        big = await w.server.request(
            "PUT", url, w.device, content=json.dumps({"value": "x" * 5000}).encode()
        )
        assert big.status_code == 413
        for content in (b"[1]", b"not json", b'{"value": 3}', b"{}", b'{"other": "x"}'):
            response = await w.server.request("PUT", url, w.device, content=content)
            assert response.status_code == 400, content
            assert "value" in response.json()["error"]
        assert w.config() == before
        assert not w.reloads


async def test_set_14_each_call_names_the_fields_it_needs(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        both = await w.server.request(
            "POST", "/api/config/requests", w.device, json={"name": "shell.trusted"}
        )
        assert both.status_code == 400
        assert "name" in both.json()["error"]
        assert "value" in both.json()["error"]
        key = await w.server.request("POST", "/api/keys/openai", w.device, json={"value": SECRET})
        assert key.status_code == 400
        assert "key" in key.json()["error"]
        assert SECRET not in key.text
        confirm = await w.server.request(
            "POST", "/api/keys/openai/confirm", w.device, json={"key": "x"}
        )
        assert confirm.status_code == 400
        assert "confirmation" in confirm.json()["error"]


async def test_set_14_the_reply_that_carries_a_confirmation_is_never_cached(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        response = await w.server.request(
            "POST", "/api/keys/openai", w.device, json={"key": SECRET}
        )
        assert response.headers["cache-control"] == "no-store"
        assert set(response.json()) == {"confirmation"}


async def test_set_14_a_key_for_an_unknown_provider_or_a_bad_key_is_refused(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        for url, key in (
            ("/api/keys/nonsense", SECRET),
            ("/api/keys/ollama", SECRET),
            ("/api/keys/openai", ""),
        ):
            response = await w.server.request("POST", url, w.device, json={"key": key})
            assert response.status_code == 400, url
            assert response.json()["error"]
            assert SECRET not in response.text


async def test_set_14_a_confirmed_key_says_which_provider_and_reloads(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        ident = (
            await w.server.request("POST", "/api/keys/gemini", w.device, json={"key": SECRET})
        ).json()["confirmation"]
        wrong = await w.server.request(
            "POST", "/api/keys/openai/confirm", w.device, json={"confirmation": ident}
        )
        assert wrong.status_code == 400
        assert not w.reloads
        right = await w.server.request(
            "POST", "/api/keys/gemini/confirm", w.device, json={"confirmation": ident}
        )
        assert right.json() == {"provider": "gemini", "set": True}
        assert len(w.reloads) == 1
        again = await w.server.request(
            "POST", "/api/keys/gemini/confirm", w.device, json={"confirmation": ident}
        )
        assert again.status_code == 400
        assert len(w.reloads) == 1


async def test_set_14_an_unknown_confirmation_is_refused_without_reloading(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        response = await w.server.request(
            "POST", "/api/keys/openai/confirm", w.device, json={"confirmation": "nope"}
        )
        assert response.status_code == 400
        assert not w.reloads


async def test_set_14_the_config_lists_every_field_a_device_needs(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        body = (await w.server.request("GET", "/api/config", w.device)).json()
        row = next(s for s in body["settings"] if s["name"] == "model")
        assert set(row) == {
            "name",
            "value",
            "default",
            "source",
            "tier",
            "applies_now",
            "description",
        }
        assert row["description"]
        assert row["value"] == '"openai:gpt-4.1-mini"'
        assert {s["tier"] for s in body["settings"]} > {"plain"}


async def test_set_14_only_the_documented_methods_reach_each_config_route(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        for method, url in (
            ("POST", "/api/config"),
            ("GET", "/api/config/requests"),
            ("GET", "/api/config/model"),
            ("POST", "/api/config/model"),
            ("GET", "/api/keys/openai"),
            ("PUT", "/api/keys/openai"),
            ("GET", "/api/keys/openai/confirm"),
        ):
            response = await w.server.request(method, url, w.device, json={})
            assert response.status_code == 405, (method, url)


async def test_set_14_a_waiting_request_shows_the_user_what_who_and_how(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        made = await w.server.request(
            "POST",
            "/api/config/requests",
            w.device,
            json={"name": "shell.trusted", "value": "make"},
        )
        assert made.status_code == 202
        body = made.json()
        assert set(body) == {"id", "status"}
        assert body["status"] == "waiting for approval"
        found = await _waiting(w)
        assert found["id"] == body["id"]
        assert found["tool"] == "change_config"
        assert found["agent"] == "phone"
        assert "make" in found["summary"]
        assert found["reason"]


async def test_set_14_a_bad_widening_request_is_refused_with_its_reason(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        response = await w.server.request(
            "POST", "/api/config/requests", w.device, json={"name": "nonsense", "value": "x"}
        )
        assert response.status_code == 400
        assert response.json()["error"]
        assert not (await w.server.request("GET", "/approvals", w.device)).json()["approvals"]


async def test_set_14_an_approved_widening_change_reloads_and_a_denied_one_does_not(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        approver = w.server.pair_directly("tablet")
        await w.server.request(
            "POST", "/api/config/requests", w.device, json={"name": "shell.trusted", "value": "ls"}
        )
        found = await _waiting(w)
        await w.server.request(
            "POST",
            f"/approvals/{found['id']}",
            w.device,
            json={"answer": "deny", "channel": "phone"},
        )
        await _refused_rows(w)
        await asyncio.sleep(0.05)
        assert not w.reloads
        await w.server.request(
            "POST", "/api/config/requests", w.device, json={"name": "shell.trusted", "value": "ls"}
        )
        found = await _waiting(w)
        await w.server.request(
            "POST",
            f"/approvals/{found['id']}",
            approver,
            json={"answer": "approve", "channel": "phone"},
        )
        for _ in range(300):
            if w.reloads:
                break
            await asyncio.sleep(0.01)
        assert len(w.reloads) == 1


async def test_set_13_an_approved_change_that_cannot_be_audited_is_not_made_or_reloaded(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path, fail_on="config_change_requested") as w:
        before = w.config()
        await w.server.request(
            "POST", "/api/config/requests", w.device, json={"name": "shell.trusted", "value": "ls"}
        )
        found = await _waiting(w)
        await w.server.request(
            "POST",
            f"/approvals/{found['id']}",
            w.device,
            json={"answer": "approve", "channel": "phone"},
        )
        await asyncio.sleep(0.2)
        assert w.config() == before
        assert not w.reloads
        assert not [e for e in w.audit.events if e.kind == "config_changed"]


async def test_set_13_a_timed_out_request_writes_nothing_and_does_not_reload(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path, timeout=0.05) as w:
        before = w.config()
        await w.server.request(
            "POST", "/api/config/requests", w.device, json={"name": "shell.trusted", "value": "ls"}
        )
        await _refused_rows(w)
        assert w.config() == before
        assert not w.reloads
        assert not [e for e in w.audit.events if e.kind == "config_changed"]


async def test_set_10_a_device_cannot_approve_the_change_it_asked_for(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        before = w.config()
        await w.server.request(
            "POST", "/api/config/requests", w.device, json={"name": "shell.trusted", "value": "ls"}
        )
        found = await _waiting(w)
        own = await w.server.request(
            "POST",
            f"/approvals/{found['id']}",
            w.device,
            json={"answer": "approve", "channel": "phone"},
        )
        assert own.status_code == 403
        await asyncio.sleep(0.1)
        assert w.config() == before
        assert not [e for e in w.audit.events if e.kind == "config_changed"]


async def test_set_10_another_paired_device_can_approve_the_change(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        before = w.config()
        other = w.server.pair_directly("tablet")
        await w.server.request(
            "POST", "/api/config/requests", w.device, json={"name": "shell.trusted", "value": "ls"}
        )
        found = await _waiting(w)
        answered = await w.server.request(
            "POST",
            f"/approvals/{found['id']}",
            other,
            json={"answer": "approve", "channel": "phone"},
        )
        assert answered.status_code == 200
        for _ in range(200):
            if w.config() != before:
                break
            await asyncio.sleep(0.01)
        assert "ls" in w.config()


async def test_set_13_a_config_request_is_audited_when_it_is_raised(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        await w.server.request(
            "POST",
            "/api/config/requests",
            w.device,
            json={"name": "shell.trusted", "value": "make"},
        )
        [row] = [e for e in w.audit.events if e.kind == "config_change_raised"]
        assert (row.actor.kind, row.actor.name, row.outcome) == ("device", "phone", "ok")
        assert "make" in str(row.detail["change"])
        assert row.detail["status"] == "waiting for approval"
        assert not [e for e in w.audit.events if e.kind == "config_changed"]
