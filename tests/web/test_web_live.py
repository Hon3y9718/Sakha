"""The web interface in a real Safari and a real Chrome (docs/PLAN.md, WEB 24).

Run by hand by the PM, one browser at a time, because each test makes real model calls:

    uv run pytest -m live tests/web/test_web_live.py -k safari
    uv run pytest -m live tests/web/test_web_live.py -k chrome

Safari needs `safaridriver --enable` once. Chrome is driven over the DevTools protocol (there is no
chromedriver). Each test starts `agentos serve` on 127.0.0.1 in a temporary home with a 0.20 USD
daily limit, pairs the browser through its page, sends one small task whose shell commands need
approval, answers them in the browser (refuse one, approve one through both steps) and through the
API (a second device), revokes the browser, and fails on any content-security-policy violation.
The model key goes only into the server's environment and is never printed.
"""

import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from urllib.parse import urljoin

import httpx
import keyring
import pytest

from agentos.cli.secrets import LayeredSecretStore
from agentos.core.secrets import SecretError
from tests.support.cdp import CdpClient

pytestmark = pytest.mark.live

CODE = "from agentos.cli import main; raise SystemExit(main())"
ROOT = Path(os.environ.get("AGENTOS_LIVE_ROOT", Path(__file__).resolve().parents[2]))
MODELS = (("openai:gpt-4.1-mini", "OPENAI_API_KEY"), ("gemini:gemini-2.5-flash", "GEMINI_API_KEY"))
PRICES = {
    "openai:gpt-4.1-mini": (0.40, 1.60),
    "gemini:gemini-2.5-flash": (0.30, 2.50),
}
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
SAFARIDRIVER = "safaridriver"
STEP = 30  # seconds for a page step
TASK = 240  # seconds for the model to do its part
VIOLATION = re.compile(r"content security policy|refused to|CSPVIOLATION", re.IGNORECASE)
# Recorded in the page, so a violation shows up in either browser.
LISTEN = (
    "document.addEventListener('securitypolicyviolation', e => console.error('CSPVIOLATION ' + "
    "e.violatedDirective + ' ' + e.blockedURI));"
)


def _key() -> tuple[str, str, str]:
    """The first approved model whose key is present: model, key name and key (memory only)."""
    store = LayeredSecretStore(
        environ=os.environ, dotenv=ROOT / ".env", keychain=keyring, warn=lambda _t: None
    )
    for model, name in MODELS:
        try:
            return model, name, store.get(name).reveal()
        except SecretError:
            continue
    pytest.skip("no OpenAI or Gemini key in the environment, the development .env or the keychain")


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = cast("int", probe.getsockname()[1])
    return port if port >= 1024 else _free_port()


def _until[T](what: str, seconds: float, look: Callable[[], T | bool | None]) -> T:
    """Repeats `look` until it gives something, or fails naming what never happened."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = look()
        if found:
            return cast("T", found)
        time.sleep(0.5)
    pytest.fail(f"timed out after {seconds:.0f} seconds waiting for {what}")


def _stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        process.send_signal(signal.SIGTERM)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


# The browsers


class Browser:
    """What the scenario needs from a browser; each subclass drives a real one."""

    def open(self, url: str) -> None:
        raise NotImplementedError

    def run(self, expression: str) -> object:
        """The value of a read-only JavaScript expression in the current page."""
        raise NotImplementedError

    def fill(self, selector: str, text: str) -> None:
        raise NotImplementedError

    def click(self, selector: str) -> None:
        """Clicks and waits for the page that follows."""
        raise NotImplementedError

    def violations(self) -> list[str]:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def text(self) -> str:
        return str(self.run("document.body.innerText"))


class Safari(Browser):
    """Safari through `safaridriver` and the W3C WebDriver HTTP API."""

    def __init__(self) -> None:
        port = _free_port()
        self._driver = subprocess.Popen(
            [SAFARIDRIVER, "-p", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        self._http = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=60)
        self._seen: list[str] = []
        self._session = ""
        try:
            _until("safaridriver to listen", 15, self._up)
            created = self._http.post(
                "/session", json={"capabilities": {"alwaysMatch": {"browserName": "safari"}}}
            )
            assert created.status_code == 200, created.text[:300]
            self._session = created.json()["value"]["sessionId"]
        except BaseException:
            self.close()
            raise

    def _up(self) -> bool:
        try:
            return self._http.get("/status").status_code == 200
        except httpx.TransportError:
            return False

    def _call(self, method: str, path: str, body: dict[str, object] | None = None) -> object:
        response = self._http.request(method, f"/session/{self._session}{path}", json=body)
        assert response.status_code == 200, f"{path}: {response.text[:300]}"
        return response.json()["value"]

    def _harvest(self) -> None:
        """Takes the violations the current page recorded before it is left."""
        try:
            found = self.run("window.__csp || []")
        except AssertionError:
            return
        if isinstance(found, list):
            self._seen += [str(item) for item in cast("list[object]", found)]

    def _watch(self) -> None:
        self.run(
            "(document.addEventListener('securitypolicyviolation', e => "
            "(window.__csp = window.__csp || []).push('CSPVIOLATION ' + e.violatedDirective + "
            "' ' + e.blockedURI)), true)"
        )

    def open(self, url: str) -> None:
        self._harvest()
        self._call("POST", "/url", {"url": url})
        self._watch()

    def run(self, expression: str) -> object:
        return self._call(
            "POST", "/execute/sync", {"script": f"return ({expression});", "args": []}
        )

    def _element(self, selector: str) -> str:
        found = cast(
            "dict[str, str]",
            self._call("POST", "/element", {"using": "css selector", "value": selector}),
        )
        return next(iter(found.values()))

    def fill(self, selector: str, text: str) -> None:
        self._call("POST", f"/element/{self._element(selector)}/value", {"text": text})

    def click(self, selector: str) -> None:
        self._harvest()
        self.run("(window.__left = false, true)")
        self._call("POST", f"/element/{self._element(selector)}/click", {})
        # Safari answers the click before the form's page has loaded: wait for the new page.
        _until(
            "the page after the click",
            STEP,
            lambda: self.run("window.__left === undefined && document.readyState === 'complete'"),
        )
        self._watch()

    def violations(self) -> list[str]:
        self._harvest()
        messages = list(self._seen)
        try:  # safaridriver has no log command in most versions: best effort
            logged = self._http.post(f"/session/{self._session}/se/log", json={"type": "browser"})
            if logged.status_code == 200:
                for entry in cast("list[dict[str, object]]", logged.json().get("value", [])):
                    if VIOLATION.search(str(entry.get("message", ""))):
                        messages.append(str(entry["message"]))
        except httpx.HTTPError:
            pass
        return messages

    def close(self) -> None:
        try:
            if self._session:
                self._http.delete(f"/session/{self._session}")
        except httpx.HTTPError:
            pass
        finally:
            self._http.close()
            _stop(self._driver)


class Chrome(Browser):
    """Google Chrome, headless, over the DevTools protocol on a local port."""

    def __init__(self, profile: Path) -> None:
        port = _free_port()
        self._process = subprocess.Popen(
            [
                CHROME,
                "--headless=new",
                f"--remote-debugging-port={port}",
                f"--user-data-dir={profile}",
                "--no-first-run",
                "--no-default-browser-check",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._client: CdpClient | None = None
        try:
            socket_url = _until("Chrome to list a page", 30, lambda: self._page(port))
            self._client = CdpClient(socket_url)
            for method in ("Page.enable", "Runtime.enable", "Log.enable"):
                self._client.call(method)
            self._client.call("Page.addScriptToEvaluateOnNewDocument", {"source": LISTEN})
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _page(port: int) -> str | None:
        try:
            targets = httpx.get(f"http://127.0.0.1:{port}/json/list", timeout=2).json()
        except httpx.HTTPError, ValueError:
            return None
        pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
        return pages[0]["webSocketDebuggerUrl"] if pages else None

    @property
    def client(self) -> CdpClient:
        assert self._client is not None
        return self._client

    def open(self, url: str) -> None:
        since = len(self.client.events)
        self.client.call("Page.navigate", {"url": url})
        assert self.client.wait_event("Page.loadEventFired", since, STEP), f"{url} did not load"

    def run(self, expression: str) -> object:
        result = self.client.call(
            "Runtime.evaluate", {"expression": expression, "returnByValue": True}
        )
        if "exceptionDetails" in result:
            pytest.fail(f"the page script failed: {json.dumps(result['exceptionDetails'])[:300]}")
        return cast("dict[str, object]", result["result"]).get("value")

    def fill(self, selector: str, text: str) -> None:
        found = self.run(
            f"(() => {{ const e = document.querySelector({json.dumps(selector)});"
            "if (!e) return false; e.focus(); return true; })()"
        )
        assert found, f"no element {selector}"
        self.client.call("Input.insertText", {"text": text})

    def click(self, selector: str) -> None:
        since = len(self.client.events)
        found = self.run(
            f"(() => {{ const e = document.querySelector({json.dumps(selector)});"
            "if (!e) return false; e.click(); return true; })()"
        )
        assert found, f"no element {selector}"
        assert self.client.wait_event("Page.loadEventFired", since, STEP), "no page followed"

    def violations(self) -> list[str]:
        self.client.pump(1)
        found: list[str] = []
        for event in self.client.events:
            params = cast("dict[str, object]", event.get("params", {}))
            if event.get("method") == "Log.entryAdded":
                entry = cast("dict[str, object]", params.get("entry", {}))
                found.append(str(entry.get("text", "")))
            elif event.get("method") == "Runtime.consoleAPICalled":
                args = cast("list[dict[str, object]]", params.get("args", []))
                found.append(" ".join(str(a.get("value", a.get("description", ""))) for a in args))
        return [message for message in found if VIOLATION.search(message)]

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
        if self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()


# The server


@dataclass
class Served:
    base: str
    home: Path
    work: Path
    environ: dict[str, str]

    def agentos(self, *args: str) -> str:
        done = subprocess.run(
            [sys.executable, "-c", CODE, *args],
            env=self.environ,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert done.returncode == 0, f"agentos {' '.join(args[:2])} failed: {done.stderr[-300:]}"
        return done.stdout

    def pairing_code(self, name: str) -> str:
        shown = self.agentos("devices", "add", name, "--kind", "device")
        found = re.search(r"pairing code for \S+: (\S+)", shown)
        assert found, "no pairing code was printed"
        return found.group(1)

    def audit(self, sql: str) -> list[tuple[object, ...]]:
        with sqlite3.connect(f"file:{self.home / 'agentos.db'}?mode=ro", uri=True) as database:
            return database.execute(sql).fetchall()


@contextmanager
def _serving(tmp: Path, model: str, key_name: str, key: str) -> Generator[Served]:
    home = tmp / "home"
    home.mkdir(mode=0o700)
    work = (tmp / "work").resolve()
    work.mkdir()
    port = _free_port()
    price_in, price_out = PRICES[model]
    config = (
        f'model = "{model}"\nmode = "development"\n'
        f"[files]\nallowed = [{json.dumps(str(work))}]\n"
        f"[server]\nport = {port}\ndaily_spend_limit_usd = 0.20\n"
        f'[prices]\n"{model}" = {{ input = {price_in}, output = {price_out} }}\n'
    )
    (home / "config.toml").write_text(config)
    (home / "config.toml").chmod(0o600)
    names = {name for _, name in MODELS}
    clean = {k: v for k, v in os.environ.items() if k not in names}
    served = Served(f"http://127.0.0.1:{port}", home, work, {**clean, "AGENTOS_HOME": str(home)})
    # Only the server gets the key.
    process = subprocess.Popen(
        [sys.executable, "-c", CODE, "serve"],
        env={**served.environ, key_name: key},
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:

        def listening() -> bool:
            assert process.poll() is None, "agentos serve stopped at start"
            try:
                return httpx.get(f"{served.base}/", timeout=2).status_code < 500
            except httpx.TransportError:
                return False

        _until("agentos serve to listen", 60, listening)
        yield served
    finally:
        _stop(process)


# The scenario


def _request_id(browser: Browser, name: str) -> str | None:
    """The id of the waiting approval whose action names `name`, on the open approvals page."""
    action = browser.run(
        "(() => { const s = [...document.querySelectorAll('section.entry')]"
        f".find(s => s.innerText.includes({json.dumps(name)}));"
        "const f = s && s.querySelector('form'); return f ? f.getAttribute('action') : null; })()"
    )
    found = re.fullmatch(r"/approve/([0-9a-f-]+)/answer", str(action))
    return found.group(1) if found else None


def _wait_for_request(browser: Browser, base: str, name: str) -> str:
    def look() -> str | None:
        browser.open(f"{base}/approve")
        return _request_id(browser, name)

    return _until(f"an approval for {name}", TASK, look)


def _scenario(browser: Browser, served: Served) -> None:
    base, work = served.base, served.work

    # Pair through the page; the session cookie is not readable by script.
    browser.open(f"{base}/")
    browser.fill('input[name="code"]', served.pairing_code("browser"))
    browser.click('form[action="/session"] button[type="submit"]')
    assert "browser\nThis device" in browser.text()
    assert browser.run("document.cookie") == ""

    # A second device, kind device, for the API (its channel is desktop).
    paired = httpx.post(f"{base}/pair", json={"code": served.pairing_code("desktop")}, timeout=10)
    assert paired.status_code == 200
    api = {"Authorization": f"Bearer {paired.json()['token']}"}

    # The manifest and the icons load from this origin.
    manifest_url = urljoin(
        f"{base}/", str(browser.run("document.querySelector('link[rel=manifest]').href"))
    )
    manifest = httpx.get(manifest_url, timeout=10)
    assert manifest.status_code == 200
    icons = [str(i["src"]) for i in manifest.json()["icons"]]
    icons.append(str(browser.run("document.querySelector('link[rel=apple-touch-icon]').href")))
    assert len(icons) >= 3
    for icon in icons:
        loaded = httpx.get(urljoin(manifest_url, icon), timeout=10)
        assert loaded.status_code == 200
        assert loaded.content.startswith(b"\x89PNG"), icon

    # One task: three deletions, each needing approval (a deletion always asks).
    for name in ("a.txt", "b.txt", "c.txt"):
        (work / name).write_text("keep unless approved\n")
    task = (
        "Delete three files, one at a time, in this order, using the relative paths exactly "
        "as written: `a.txt`, then `b.txt`, then `c.txt`. "
        "If one is refused, do not try another way: go on to the next. "
        "Do nothing else, and finish with one short line."
    )
    browser.open(f"{base}/chat")
    browser.fill('textarea[name="text"]', task)
    browser.click('form[action="/chat"] button[type="submit"]')
    task_id = _until(
        "the task page",
        STEP,
        lambda: re.fullmatch(r"/task/([0-9a-f-]+)", str(browser.run("location.pathname"))),
    ).group(1)

    # The live task page gets an entry without a reload.
    browser.run(
        "(window.__same = true, window.__before = document.querySelectorAll('.entry').length)"
    )
    _until(
        "an entry to appear on the task page without a reload",
        TASK,
        lambda: browser.run(
            "window.__same === true && document.querySelectorAll('.entry').length > window.__before"
        ),
    )

    # Refuse the first (step one), approve the second through both steps.
    first = _wait_for_request(browser, base, "a.txt")
    browser.click(f'form[action="/approve/{first}/answer"] button.refuse')
    assert "Refused" in browser.text()
    second = _wait_for_request(browser, base, "b.txt")
    browser.click(f'form[action="/approve/{second}/answer"] button.approve')
    assert "Approve this exact action" in browser.text()
    browser.click('form[action$="/answer"] button.approve')
    assert "Approved" in browser.text()

    # The third is answered through the API from the desktop device; the browser page drops it.
    third = _wait_for_request(browser, base, "c.txt")
    waiting = httpx.get(f"{base}/approvals", headers=api, timeout=10).json()["approvals"]
    assert third in [a["id"] for a in waiting]
    answered = httpx.post(
        f"{base}/approvals/{third}",
        json={"answer": "approve", "channel": "desktop"},
        headers=api,
        timeout=10,
    )
    assert answered.status_code == 200
    browser.open(f"{base}/approve")
    assert _request_id(browser, "c.txt") is None

    # The outcome is on disk, in the audit log and on the task page.
    _until(
        "the task to finish",
        TASK,
        lambda: served.audit(
            f"SELECT 1 FROM audit_events WHERE task = '{task_id}' AND kind = 'task_finished'"
        ),
    )
    assert (work / "a.txt").exists()
    assert not (work / "b.txt").exists()
    assert not (work / "c.txt").exists()
    browser.open(f"{base}/task/{task_id}")
    page = browser.text()
    assert "a.txt" in page
    assert "b.txt" in page
    assert "refused" in page.lower()

    # Revoking the browser sends its next page to pairing.
    served.agentos("devices", "revoke", "browser")
    browser.open(f"{base}/approve")
    assert browser.run("!!document.querySelector('input[name=code]')") is True

    assert browser.violations() == []


@pytest.mark.skipif(shutil.which(SAFARIDRIVER) is None, reason="safaridriver is not installed")
def test_web_24_live_safari_pairs_chats_approves_and_signs_out(tmp_path: Path) -> None:
    model, key_name, key = _key()
    with _serving(tmp_path, model, key_name, key) as served:
        browser = Safari()
        try:
            _scenario(browser, served)
        finally:
            browser.close()


@pytest.mark.skipif(not Path(CHROME).exists(), reason="Google Chrome is not installed")
def test_web_24_live_chrome_pairs_chats_approves_and_signs_out(tmp_path: Path) -> None:
    model, key_name, key = _key()
    with _serving(tmp_path, model, key_name, key) as served:
        browser = Chrome(tmp_path / "chrome-profile")
        try:
            _scenario(browser, served)
        finally:
            browser.close()
