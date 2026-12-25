"""`agentos mcp`: a stdio pipe from another agent to the server's `POST /mcp`."""

from __future__ import annotations

from collections.abc import Iterable
from typing import cast

import httpx

from agentos.cli.remote import TIMEOUT, RemoteError, check_url
from agentos.cli.startup import Env, load_config, open_home
from agentos.core.mcp import INVALID_REQUEST, Failure, Request, Result, read_message, write_message

TOKEN_VARIABLE = "AGENTOS_CALLER_TOKEN"
SESSION_HEADER = "Mcp-Session-Id"


async def _check_token(client: httpx.AsyncClient) -> str | None:
    """Why the token cannot be used, or None if the server knows it as a client."""
    try:
        response = await client.get("/me")
    except httpx.HTTPError:
        return "could not reach the server"
    if response.status_code != 200:
        return "the server did not accept the token"
    try:
        kind = cast("dict[str, str]", response.json()).get("kind")
    except ValueError:
        return "the server sent something unexpected"
    if kind != "client":
        return "that is a device token: make a client token with `agentos devices add NAME --kind client`"  # noqa: E501
    return None


def _answer(line: str, response: httpx.Response) -> str | None:
    """The line to print for the server's answer: its own message, or an error for the request."""
    if response.status_code == 202:
        return None
    if isinstance(read_message(response.content), Result | Failure):
        return response.text
    sent = read_message(line.encode())
    id_ = sent.id if isinstance(sent, Request) else None
    reason = f"the server answered {response.status_code}"
    return write_message(Failure(id_, INVALID_REQUEST, reason)).decode()


async def run_mcp(env: Env, lines: Iterable[str]) -> int:
    """Pipes each line to the server and prints each answer; 1 if the token cannot be used."""
    token = env.environ.get(TOKEN_VARIABLE)
    if not token:
        env.err(f"{TOKEN_VARIABLE} is not set: put a client token in it")
        return 1
    try:
        server = check_url(load_config(open_home(env)).mcp.server)
    except RemoteError as error:
        env.err(str(error))
        return 1
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(
        base_url=server, headers=headers, transport=env.remote_transport, timeout=TIMEOUT
    ) as client:
        if (problem := await _check_token(client)) is not None:
            env.err(problem)
            return 1
        for line in lines:
            if not line.strip():
                continue
            try:
                response = await client.post("/mcp", content=line.encode())
            except httpx.HTTPError:
                env.err("lost the server")
                return 1
            if SESSION_HEADER in response.headers:
                client.headers[SESSION_HEADER] = response.headers[SESSION_HEADER]
            if (printed := _answer(line, response)) is not None:
                env.out(printed)
    return 0
