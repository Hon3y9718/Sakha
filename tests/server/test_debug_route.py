"""Acceptance tests for the debug file over the API (docs/PLAN.md, DBG 6 and 9)."""

import io
import zipfile
from pathlib import Path

import pytest

from agentos.core.devices import DeviceKind
from agentos.core.ids import TaskId
from tests.server.harness import KEY, Server, serving
from tests.support.model import says

pytestmark = pytest.mark.anyio

FILES = {
    "timeline.md",
    "events.jsonl",
    "config.redacted.toml",
    "environment.json",
    "README.txt",
}
PRIVATE = "my private plan: buy a house"
REPLY = "the secret answer is blue"
OPTIONS = {"config_text": lambda: f'model = "openai:gpt-test"\nnote = "{KEY}"\n'}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def finished(server: Server, token: str, text: str = PRIVATE) -> str:
    task_id = await server.send(token, text)
    await server.ended(token, task_id)
    return task_id


def files_of(body: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        return {name: archive.read(name).decode() for name in archive.namelist()}


async def test_dbg_9_a_device_gets_the_summary_zip_of_a_task(tmp_path: Path) -> None:
    async with serving(tmp_path, says(REPLY), options=OPTIONS, with_logs=True) as server:
        token = server.pair_directly("laptop")
        task_id = await finished(server, token)
        response = await server.request("GET", f"/tasks/{task_id}/debug", token)
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/zip"
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["content-disposition"] == (
            f'attachment; filename="agentos-debug-{task_id}.zip"'
        )
        files = files_of(response.content)
        assert set(files) == FILES
        assert task_id in files["timeline.md"]
        for text in files.values():
            assert PRIVATE not in text
            assert REPLY not in text
            assert KEY not in text


async def test_dbg_6_a_client_token_cannot_get_the_debug_file_even_of_its_own_task(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("ok"), options=OPTIONS) as server:
        client = server.pair_directly("tool", DeviceKind.CLIENT)
        task_id = await finished(server, client)
        response = await server.request("GET", f"/tasks/{task_id}/debug", client)
        assert response.status_code == 403
        assert "zip" not in response.headers["content-type"]
        assert [e for e in server.runtime.audit.without_task() if e.kind == "debug_exported"] == []


async def test_dbg_9_a_task_that_does_not_exist_is_not_found(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        token = server.pair_directly("laptop")
        for bad in (str(TaskId.new()), "nonsense"):
            response = await server.request("GET", f"/tasks/{bad}/debug", token)
            assert response.status_code == 404


async def test_dbg_9_without_a_token_the_debug_file_is_refused(tmp_path: Path) -> None:
    async with serving(tmp_path, says("ok"), options=OPTIONS) as server:
        task_id = await finished(server, server.pair_directly("laptop"))
        response = await server.request("GET", f"/tasks/{task_id}/debug")
        assert response.status_code == 401


async def test_dbg_9_the_export_is_audited_with_the_device_and_no_content(tmp_path: Path) -> None:
    async with serving(tmp_path, says(REPLY), options=OPTIONS) as server:
        token = server.pair_directly("laptop")
        task_id = await finished(server, token)
        await server.request("GET", f"/tasks/{task_id}/debug", token)
        [event] = [e for e in server.runtime.audit.without_task() if e.kind == "debug_exported"]
        assert event.actor.kind == "device"
        assert event.actor.name == "laptop"
        assert event.detail == {
            "tasks": [task_id],
            "level": "summary",
            "file": f"agentos-debug-{task_id}.zip",
        }
        assert PRIVATE not in str(event.detail)


async def test_dbg_9_the_downloaded_readme_does_not_claim_it_was_made_by_the_cli(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says(REPLY), options=OPTIONS) as server:
        token = server.pair_directly("laptop")
        task_id = await finished(server, token)
        response = await server.request("GET", f"/tasks/{task_id}/debug", token)
        readme = files_of(response.content)["README.txt"]
        assert "agentos debug export" not in readme
        assert "not sent anywhere" not in readme
        assert "server" in readme
