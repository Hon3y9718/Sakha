"""The not found and server error pages: in the shell when signed in, bare otherwise."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

from agentos.web.guard import SECURITY_HEADERS
from agentos.web.render import render
from agentos.web.session import Sessions

Handler = Callable[[Request, Exception], Awaitable[Response]]


class Errors:
    """Error pages for browsers; any other client gets the plain status text."""

    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    def handlers(self) -> dict[int, Handler]:
        """The Starlette exception handlers for 404 and 500."""
        return {404: self._not_found, 500: self._server_error}

    def _page(self, request: Request, status: int, title: str, text: str) -> Response:
        if "text/html" not in request.headers.get("accept", ""):
            return PlainTextResponse(title, status)
        body = render("message", title=title, text=text)
        device = self._sessions.device(request)
        return self._sessions.shell.page(device, title, "message", body, status)

    async def _not_found(self, request: Request, exc: Exception) -> Response:
        return self._page(request, 404, "Page not found", "There is nothing at this address.")

    async def _server_error(self, request: Request, exc: Exception) -> Response:
        response = self._server_page(request)
        # Starlette runs this handler outside the guard, so the headers are added here
        for name, value in SECURITY_HEADERS:
            response.headers[name.decode()] = value.decode()
        response.headers["Cache-Control"] = "no-store"
        return response

    def _server_page(self, request: Request) -> Response:
        text = "Something went wrong on the server. Nothing was changed by this page."
        try:
            return self._page(request, 500, "Something went wrong", text)
        except Exception:  # noqa: BLE001 - the error page must not fail for what failed before
            if "text/html" not in request.headers.get("accept", ""):
                return PlainTextResponse("Something went wrong", 500)
            body = render("message", title="Something went wrong", text=text)
            return self._sessions.shell.page(None, "Something went wrong", "message", body, 500)
