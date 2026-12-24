"""Acceptance tests for the web base: pages, files, headers, the script (WEB 1, 7, 9, 10)."""

import re
from html.parser import HTMLParser
from pathlib import Path

import httpx
import pytest

from agentos.web.guard import WebSettings
from tests.server.harness import KEY, Server, serving

pytestmark = pytest.mark.anyio

OPTIONS = {"web": WebSettings("127.0.0.1", 8765)}
HOST = {"Host": "127.0.0.1:8765"}
SCRIPT = Path(__file__).parents[2] / "src/agentos/web/static/agentos.js"

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; "
    "connect-src 'self'; manifest-src 'self'; form-action 'self'; frame-ancestors 'none'; "
    "base-uri 'none'"
)
HEADERS = {
    "content-security-policy": CSP,
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "permissions-policy": "microphone=(), camera=(), geolocation=()",
}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def get(server: Server, url: str, token: str | None = None) -> httpx.Response:
    return await server.request("GET", url, token, headers=HOST)


class Page(HTMLParser):
    """The addresses a page points at and anything in it that could run code or style."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.addresses: list[str] = []
        self.problems: list[str] = []
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "style" or (tag == "script" and not dict(attrs).get("src")):
            self.problems.append(f"inline {tag}")
        for name, value in attrs:
            text = value or ""
            if name.startswith("on") or name == "style":
                self.problems.append(f"{name} attribute")
            if text.strip().lower().startswith("javascript:"):
                self.problems.append("javascript address")
            if name in ("src", "href", "action", "formaction", "data", "srcset", "poster"):
                self.addresses.append(text)


async def test_web_1_the_page_the_script_and_the_style_sheet_come_from_this_server(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        home = await get(server, "/")
        assert home.status_code == 200
        assert home.headers["content-type"].startswith("text/html")
        addresses = Page(home.text).addresses
        assert "/static/agentos.css" in addresses
        assert "/static/agentos.js" in addresses
        assert all(a.startswith("/") and not a.startswith("//") for a in addresses)
        script = await get(server, "/static/agentos.js")
        style = await get(server, "/static/agentos.css")
        assert script.headers["content-type"].split(";")[0] in (
            "text/javascript",
            "application/javascript",
        )
        assert style.headers["content-type"].startswith("text/css")
        assert script.content == SCRIPT.read_bytes()


async def test_web_1_static_files_have_no_listing_and_no_way_out_of_their_folder(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        for url in ("/static", "/static/", "/static/../app.py", "/static/%2e%2e/app.py"):
            response = await get(server, url)
            assert response.status_code in (307, 404), url
            assert b"app.py" not in response.content, url
            assert b"agentos.js" not in response.content, url


async def test_web_7_every_response_carries_the_security_headers(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        token = server.pair_directly("laptop")
        responses = [
            await get(server, "/"),
            await get(server, "/static/agentos.js"),
            await get(server, "/static/agentos.css"),
            await get(server, "/static/missing"),
            await get(server, "/nothing-here"),
            await get(server, "/tasks"),  # the API, refused
            await get(server, "/tasks", token),  # the API, allowed
            await server.request("GET", "/", headers={"Host": "evil.example"}),  # refused host
        ]
        for response in responses:
            for name, value in HEADERS.items():
                assert response.headers[name] == value, (response.url, name)
        assert responses[0].headers["cache-control"] == "no-store"


async def test_web_7_without_web_settings_the_app_is_the_api_alone(tmp_path: Path) -> None:
    async with serving(tmp_path) as server:
        response = await server.request("GET", "/")
        assert response.status_code == 404
        assert "content-security-policy" not in response.headers


async def test_web_7_no_page_runs_inline_code_or_points_at_another_host(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        page = Page((await get(server, "/")).text)
        assert page.problems == []
        assert all(a.startswith("/") and not a.startswith("//") for a in page.addresses)


async def test_web_10_no_response_holds_a_provider_key_or_a_token(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        token = server.pair_directly("laptop")
        urls = ("/", "/static/agentos.js", "/static/agentos.css", "/nothing-here")
        bodies = [(await get(server, url)).text for url in urls]
        assert [body for body in bodies if KEY in body or token in body] == []


BAD_SCRIPTS = [
    "el.innerHTML = x;",
    "el.outerHTML = x;",
    "el.insertAdjacentHTML('beforeend', x);",
    "document.write(x);",
    "eval(x);",
    "new Function(x)();",
    "setTimeout('run()', 5);",
    "setInterval(`run()`, 5);",
    "frame.srcdoc = x;",
    "a.href = x;",
    "img.src = x;",
    "f.action = x;",
    "a.setAttribute('href', x);",
    "fetch(u, {method: 'POST'});",
    "new XMLHttpRequest();",
    "form.submit();",
    "button.click();",
    "el.dispatchEvent(e);",
    "const u = 'http://example.com/x';",
    "const u = 'https://example.com/x';",
    "const u = '//example.com/x';",
]
FORBIDDEN = re.compile(
    r"innerHTML|outerHTML|insertAdjacentHTML|document\s*\.\s*write|\beval\b|\bFunction\b"
    r"|set(?:Timeout|Interval)\s*\(\s*[\"'`]|srcdoc"
    r"|\.\s*(?:href|src|action)\s*=(?!=)|setAttribute\s*\(\s*[\"'](?:href|src|action)"
    r"|method\s*:\s*[\"'`](?!GET[\"'`])|XMLHttpRequest|\.submit\s*\(|\.click\s*\("
    r"|dispatchEvent|https?://|[\"'`]//",
    re.IGNORECASE,
)


def test_web_9_the_script_makes_no_html_no_links_and_no_requests_of_its_own() -> None:
    assert [source for source in BAD_SCRIPTS if not FORBIDDEN.search(source)] == []
    assert FORBIDDEN.search(SCRIPT.read_text()) is None
