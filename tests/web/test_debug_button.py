"""Acceptance tests for the "Download debug file" button on the task page (DBG 9)."""

import io
import zipfile
from pathlib import Path

import pytest

from tests.server.harness import KEY, serving
from tests.support.model import says
from tests.web.test_chat import post, send, task_id_of, task_page
from tests.web.test_session import HEADERS, Forms, paired_browser
from tests.web.test_shell import SETTINGS

pytestmark = pytest.mark.anyio

OPTIONS = {**SETTINGS, "config_text": lambda: f'note = "{KEY}"\n'}
PRIVATE = "my private plan: buy a house"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def test_dbg_9_the_task_page_has_a_download_form_with_a_form_token(tmp_path: Path) -> None:
    async with serving(tmp_path, says("ok"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, PRIVATE))
        page = await task_page(server, cookie, task_id)
        [(_, method, fields)] = [
            form for form in Forms(page.text).forms if form[0] == f"/task/{task_id}/debug"
        ]
        assert method == "post"
        assert fields["form_token"]
        assert "Download debug file" in page.text


async def test_dbg_9_posting_with_the_form_token_returns_the_zip_and_audits_the_browser(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("ok"), options=OPTIONS) as server:
        cookie = await paired_browser(server, "laptop")
        task_id = task_id_of(await send(server, cookie, PRIVATE))
        await server.ended(server.pair_directly("watcher"), task_id)
        url = f"/task/{task_id}/debug"
        response = await post(server, cookie, url, {}, token_page=f"/task/{task_id}")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/zip"
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["content-disposition"] == (
            f'attachment; filename="agentos-debug-{task_id}.zip"'
        )
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert len(archive.namelist()) == 5
            for name in archive.namelist():
                text = archive.read(name).decode()
                assert PRIVATE not in text
                assert KEY not in text
        [event] = [e for e in server.runtime.audit.without_task() if e.kind == "debug_exported"]
        assert event.actor.name == "laptop"
        assert event.detail["level"] == "summary"


async def test_dbg_9_posting_without_the_form_token_is_refused(tmp_path: Path) -> None:
    async with serving(tmp_path, says("ok"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, PRIVATE))
        url = f"/task/{task_id}/debug"
        for token in ("", "wrong"):
            response = await post(
                server, cookie, url, {}, token_page=f"/task/{task_id}", token=token
            )
            assert response.status_code >= 400
            assert "zip" not in response.headers.get("content-type", "")
        assert [e for e in server.runtime.audit.without_task() if e.kind == "debug_exported"] == []


async def test_dbg_9_posting_without_a_session_gives_no_file(tmp_path: Path) -> None:
    async with serving(tmp_path, says("ok"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, PRIVATE))
        response = await server.request("POST", f"/task/{task_id}/debug", headers=HEADERS)
        assert "zip" not in response.headers.get("content-type", "")
