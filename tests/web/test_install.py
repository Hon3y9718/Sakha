"""Acceptance tests for installing the web interface as a window, its font and motion (WEB 22)."""

import json
from pathlib import Path

import httpx
import pytest

from tests.server.harness import Server, serving
from tests.support.model import says
from tests.web.test_app import CSP, OPTIONS, Page, get
from tests.web.test_approvals import asked, pending_list, review
from tests.web.test_chat import send, task_id_of, task_page
from tests.web.test_session import paired_browser, with_cookie

pytestmark = pytest.mark.anyio

STATIC = Path(__file__).parents[2] / "src/agentos/web/static"
MOTION = "/static/vendor/motion-15.0.3.js"
PNG = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Links(Page):
    """The `<link>` tags of a page by their `rel`."""

    def __init__(self, page: str) -> None:
        self.by_rel: dict[str, dict[str, str | None]] = {}
        super().__init__(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        super().handle_starttag(tag, attrs)
        values = dict(attrs)
        if tag == "link":
            self.by_rel[values.get("rel") or ""] = values


async def png_size(server: Server, address: str) -> tuple[int, int]:
    response = await get(server, address)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(PNG)
    return int.from_bytes(response.content[16:20]), int.from_bytes(response.content[20:24])


async def test_web_22_the_page_links_a_manifest_served_from_this_origin(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        links = Links((await get(server, "/")).text)
        address = links.by_rel["manifest"]["href"]
        assert address is not None
        assert address.startswith("/")
        assert not address.startswith("//")
        response = await get(server, address)
        assert response.status_code == 200
        assert response.headers["content-type"].split(";")[0] == "application/manifest+json"
        manifest = json.loads(response.text)
        assert manifest["name"] == "AgentOS"
        assert manifest["display"] == "standalone"
        assert manifest["start_url"] == "/"
        assert manifest["scope"] == "/"
        assert manifest["theme_color"] == "#1f5fa8"
        assert manifest["background_color"] == "#f7f8f9"
        assert response.headers["content-security-policy"] == CSP


async def test_web_22_the_icons_are_pictures_on_this_origin_at_the_sizes_browsers_ask_for(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        manifest = json.loads((await get(server, "/static/manifest.webmanifest")).text)
        sizes: dict[str, tuple[int, int]] = {}
        for icon in manifest["icons"]:
            assert icon["type"] == "image/png"
            assert icon["src"].startswith("/")
            assert not icon["src"].startswith("//")
            sizes[icon["sizes"]] = await png_size(server, icon["src"])
        assert sizes == {"192x192": (192, 192), "512x512": (512, 512)}
        links = Links((await get(server, "/")).text)
        touch = links.by_rel["apple-touch-icon"]["href"]
        assert touch is not None
        assert await png_size(server, touch) == (180, 180)
        assert links.by_rel["icon"]["href"] in {i["src"] for i in manifest["icons"]}


async def test_web_22_nothing_registers_a_service_worker_or_keeps_pages_for_offline_use(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("hi"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        pages = ["/", "/chat", "/approve", "/devices", "/status", "/history", "/logs"]
        bodies = [(await server.request("GET", p, headers=with_cookie(cookie))).text for p in pages]
        bodies.append(
            (await task_page(server, cookie, task_id_of(await send(server, cookie, "x")))).text
        )
        for body in bodies:
            assert "serviceworker" not in body.lower()
            assert "sw.js" not in body
        for path in STATIC.iterdir():
            if path.suffix in (".js", ".webmanifest", ".css"):
                assert "serviceworker" not in path.read_text(encoding="utf-8").lower(), path
        manifest = json.loads((STATIC / "manifest.webmanifest").read_text(encoding="utf-8"))
        assert "serviceworker" not in json.dumps(manifest).lower()
        assert not list(STATIC.rglob("*sw*.js"))
        for address in ("/sw.js", "/service-worker.js", "/static/sw.js"):
            assert (await get(server, address)).status_code == 404


async def test_web_22_the_font_is_served_from_this_origin_and_the_style_sheet_uses_it_first(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        style = (await get(server, "/static/themes.css")).text
        default = style.split('html[data-theme="concierge"]{', 1)[1].split("}", 1)[0]
        assert '--font-ui:"Hanken Grotesk",' in default
        assert "font-display:swap" in style
        assert "http://" not in style
        assert "https://" not in style
        assert '"Inter' not in style
        for name in ("hanken-grotesk-latin-wght-normal", "hanken-grotesk-latin-ext-wght-normal"):
            address = f"/static/vendor/{name}.woff2"
            assert f'url("{address}")' in style
            response = await get(server, address)
            assert response.status_code == 200
            assert response.content[:4] == b"wOF2"


async def test_web_22_motion_is_loaded_on_the_task_page_and_never_on_the_approvals_pages(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("done"), options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        task = await task_page(server, cookie, task_id_of(await send(server, cookie, "hi")))
        addresses = Page(task.text).addresses
        assert MOTION in addresses
        assert (await get(server, MOTION)).status_code == 200
        assert task.headers["content-security-policy"] == CSP
        request, _ = await asked(server)
        listing = await server.request("GET", "/approve", headers=with_cookie(cookie))
        detail = await review(server, cookie, request)
        for page in (listing, detail):
            assert page.status_code == 200
            assert "vendor" not in page.text
            assert "motion" not in page.text.lower()


async def test_web_22_every_page_takes_its_files_from_this_origin_only(tmp_path: Path) -> None:
    async with serving(tmp_path, says("done"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task = task_id_of(await send(server, cookie, "hi"))
        pages: list[httpx.Response] = [
            await server.request("GET", p, headers=with_cookie(cookie))
            for p in ("/", "/chat", "/approve", "/devices", "/status", "/history", "/logs")
        ]
        pages.append(await task_page(server, cookie, task))
        pages.append(await get(server, "/"))
        for response in pages:
            page = Page(response.text)
            assert page.problems == []
            assert all(a.startswith("/") and not a.startswith("//") for a in page.addresses)
            assert response.headers["content-security-policy"] == CSP
            for address in page.addresses:
                if address.startswith("/static/"):
                    assert (await get(server, address)).status_code == 200, address
