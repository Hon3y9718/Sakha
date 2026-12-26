"""Opens the chat: starts up like every other command, then hands the terminal to the app."""

from __future__ import annotations

import asyncio
from ipaddress import ip_address

from agentos.cli.app import ChatApp
from agentos.cli.daemon import DaemonError
from agentos.cli.errors import StartupError
from agentos.cli.history import History, history_path
from agentos.cli.home import HomeError
from agentos.cli.owntools import own_tools
from agentos.cli.runtime import build_runtime
from agentos.cli.secrets import LayeredSecretStore, dotenv_path_for
from agentos.cli.serve import address_text, start_background
from agentos.cli.startup import Env, Startup, start_up
from agentos.cli.wizards import SANDBOX_STEP, doctor_lines
from agentos.core.config import ConfigError, ServerConfig


def farewell(tasks_run: int) -> str:
    """The one plain line printed when the chat closes."""
    if tasks_run == 0:
        return "No tasks ran this session."
    noun = "task" if tasks_run == 1 else "tasks"
    return f"{tasks_run} {noun} ran this session. List them with: agentos tasks"


def server_notice(env: Env, server: ServerConfig) -> str | None:
    """Starts the background server for the chat if it should; returns the one notice to show."""
    if not server.start_with_chat:
        return None
    if not ip_address(server.listen).is_loopback:
        return f"The server was not started: it listens on {server.listen}. Run agentos serve."
    try:
        result = start_background(env)
    except (DaemonError, StartupError, ConfigError, HomeError) as error:
        return f"The server did not start: {error}"
    where = address_text(result.info)
    if result.already_running:
        return f"The server is already running at {where}."
    return (
        f"The server was started on {where}. It keeps running after the chat closes; "
        "stop it with: agentos stop"
    )


async def _chat(env: Env, started: Startup) -> int:
    notice = server_notice(env, started.config.server)
    # Warnings from the store were shown at startup; later ones must not draw over the screen.
    store = LayeredSecretStore(
        environ=env.environ,
        dotenv=dotenv_path_for(started.config.mode, env.cwd),
        keychain=env.keychain,
        warn=lambda _text: None,
    )
    runtime = await build_runtime(
        started.config,
        home=started.home,
        user_home=env.user_home,
        key=started.key,
        transport=env.transport,
        trash=env.trash,
        runner_command=env.runner_command,
        log_level=started.log_level,
        own_tools=own_tools(env, started.home, store),
    )
    if notice is not None:
        runtime.notices = (*runtime.notices, notice)
    # The chat's shell already started, so the sandbox check is left out of what it reports.
    runtime.findings = lambda: doctor_lines(env, frozenset({SANDBOX_STEP}))
    try:
        # A server's secrets come from the keychain only, never from the environment or `.env`.
        await runtime.start_connectors(
            started.config,
            LayeredSecretStore(
                environ={}, dotenv=None, keychain=env.keychain, warn=lambda _text: None
            ),
        )
        app = ChatApp(
            runtime=runtime,
            config=started.config,
            history=History(history_path(started.home, env.cwd), runtime.redactor),
            store=store,
            key_source=started.key_source,
            cwd=env.cwd,
            stream_text=True,
            home=started.home,
            trust_cwd=True,
        )
        await app.run_async()
    finally:
        await runtime.stop_connectors()
        runtime.close()
    return app.tasks_run


def run_chat(env: Env) -> int:
    """Starts everything and runs the chat until it is closed; returns the exit code."""
    tasks_run = asyncio.run(_chat(env, start_up(env)))
    env.out(farewell(tasks_run))
    return 0
