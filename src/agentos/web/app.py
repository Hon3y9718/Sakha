"""The web interface's routes, mounted on the server app."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from starlette.responses import HTMLResponse
from starlette.routing import BaseRoute, Mount
from starlette.staticfiles import StaticFiles

from agentos.web.render import Fragment

if TYPE_CHECKING:
    from agentos.web.chat import Chat
    from agentos.web.session import Sessions


def page(body: Fragment, status: int = 200) -> HTMLResponse:
    """A page for the browser; it is never kept by the browser or a proxy."""
    return HTMLResponse(body, status, {"Cache-Control": "no-store"})


def web_routes(sessions: Sessions, chat: Chat) -> list[BaseRoute]:
    """The pages, the session routes and the script and style sheet under `/static`."""
    static = Path(__file__).parent / "static"
    return [*sessions.routes(), *chat.routes(), Mount("/static", StaticFiles(directory=static))]
