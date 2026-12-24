"""The web interface's routes, mounted on the server app."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from starlette.responses import HTMLResponse
from starlette.routing import BaseRoute, Mount, Route
from starlette.staticfiles import StaticFiles

from agentos.web.render import Fragment, render

if TYPE_CHECKING:
    from agentos.web.session import Sessions


def page(body: Fragment, status: int = 200) -> HTMLResponse:
    """A page for the browser; it is never kept by the browser or a proxy."""
    return HTMLResponse(body, status, {"Cache-Control": "no-store"})


_NAV = {
    "home": "/",
    "pairing": "/",
    "chat": "/chat",
    "approvals": "/approve",
    "devices": "/devices",
    "status": "/status",
    "history": "/history",
}


def framed(title: str, name: str, main: Fragment, status: int = 200) -> HTMLResponse:
    """A page in the common frame: titled "<title> - AgentOS", its nav link marked as current."""
    html = render("frame", title=f"{title} - AgentOS", page=name, main=main)
    if (href := _NAV.get(name)) is not None:  # the nav comes first, so the first match is its link
        html = Fragment(
            html.replace(f'<a href="{href}">', f'<a href="{href}" aria-current="page">', 1)
        )
    return page(html, status)


def notice_tone(status: int) -> str:
    """The extra class of a notice: refused and failed results look different from good news."""
    return " danger" if status >= 400 else ""


def web_routes(sessions: Sessions, pages: list[Route]) -> list[BaseRoute]:
    """The pages, the session routes and the script and style sheet under `/static`."""
    static = Path(__file__).parent / "static"
    return [*sessions.routes(), *pages, Mount("/static", StaticFiles(directory=static))]
