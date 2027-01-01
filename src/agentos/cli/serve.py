"""`agentos serve`: the headless server. Tasks come only from paired devices and clients."""

from __future__ import annotations

import asyncio
import contextlib
import signal
import socket
import sys
import time
import uuid
from collections.abc import Awaitable, Callable, Generator
from contextlib import ExitStack
from importlib.metadata import version
from ipaddress import ip_address

import uvicorn
from pydantic import ValidationError

from agentos.cli import daemon
from agentos.cli.daemon import DaemonError, ServerInfo, ServerLock
from agentos.cli.devices import CONSOLE, DEVICES_NAME
from agentos.cli.home import DATABASE_NAME, HomeError, read_config
from agentos.cli.runtime import Runtime, StartupError, build_runtime, find_key, switch_model
from agentos.cli.scheduler import OrderScheduler
from agentos.cli.secrets import LayeredSecretStore
from agentos.cli.settingsvc import SettingsService
from agentos.cli.startup import Env, Startup, load_config, open_home, start_up
from agentos.core.approval import Approver
from agentos.core.audit import Actor, AuditError, AuditEvent, Outcome
from agentos.core.config import Config, ConfigError, ServerConfig
from agentos.core.devices import FailureLimiter
from agentos.core.ids import TaskId, UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.pending import PendingApprovals
from agentos.core.reporter import AgentEvent, Reporter, TaskStarted
from agentos.core.secrets import Redactor
from agentos.core.task import Origin, Task, TaskStatus, TaskStoreError
from agentos.core.time import Clock, SystemClock
from agentos.server.app import create_app
from agentos.server.approvals import ServerApprover
from agentos.store.audit import SqliteAuditLog
from agentos.store.devices import SqliteDeviceStore
from agentos.store.orders import SqliteOrderStore
from agentos.store.tasks import SqliteTaskStore
from agentos.web.guard import WebSettings
from agentos.web.pages import StatusInfo

GRACEFUL_SECS = 3  # open connections get this long to finish when the server stops
TASK_STOP_SECS = 3  # cancelled tasks get this long to wind up; together well under 10 seconds
SWEEP_SECS = 24 * 60 * 60  # how often the outcomes derived from Google are swept
SERVER = Actor("system", "server")


def check_listen(listen: str) -> None:
    """Raises `StartupError` unless the address is loopback, Tailscale or a private network."""
    try:
        ServerConfig(listen=listen)
    except ValidationError as error:
        raise StartupError(
            f"[server] listen {listen!r} is not allowed: {error.errors()[0]['msg']}"
        ) from None


def _event(runtime: Runtime, task: TaskId, kind: str, outcome: Outcome, detail: JsonObject) -> None:
    runtime.audit.append(
        AuditEvent(
            uuid.uuid7(),
            runtime.clock.now(),
            runtime.user,
            task,
            SERVER,
            kind,
            outcome,
            detail,
        )
    )


def recover_crashed_tasks(runtime: Runtime) -> None:
    """Records the API tasks a crash left running as failed. Nothing is resumed."""
    reason = "server stopped"
    for task in runtime.tasks.fail_running_api_tasks(runtime.clock.now(), reason):
        _event(runtime, task, "task_finished", "error", {"status": "failed", "reason": reason})


class _Noting:
    """Passes events on and tells the tracker which task this run turned out to be."""

    def __init__(self, tracker: TaskTracker, run: asyncio.Task[object], reporter: Reporter) -> None:
        self._tracker = tracker
        self._run = run
        self._reporter = reporter

    def report(self, event: AgentEvent) -> None:
        if isinstance(event, TaskStarted):
            self._tracker.running[self._run] = event.task
        self._reporter.report(event)


class TaskTracker:
    """Runs tasks on the runtime and remembers them, so a stop can cancel and record each one."""

    def __init__(self, runtime: Runtime, pending: PendingApprovals) -> None:
        self._runtime = runtime
        self._pending = pending
        self.running: dict[asyncio.Task[object], TaskId | None] = {}
        self._stopping = False

    async def run_task(
        self, text: str, *, approver: Approver, reporter: Reporter, origin: Origin
    ) -> tuple[Task, TaskStatus]:
        """Runs the task; once the server is stopping, none is started."""
        current = asyncio.current_task()
        assert current is not None  # always called from inside a task
        if self._stopping:
            raise asyncio.CancelledError
        self.running[current] = None
        try:
            return await self._runtime.run_task(
                text,
                approver=approver,
                reporter=_Noting(self, current, reporter),
                origin=origin,
            )
        finally:
            del self.running[current]

    def stop(self) -> None:
        """Cancels every running task, recording why, and ends their open approvals."""
        self._stopping = True
        for run, task in tuple(self.running.items()):
            run.cancel()
            if task is not None:
                with contextlib.suppress(AuditError):  # stopping must go on whatever happens
                    _event(
                        self._runtime, task, "task_cancelled", "ok", {"reason": "server stopping"}
                    )
        self._pending.cancel_all()

    async def wait(self, seconds: float) -> None:
        """Waits for the cancelled tasks to end, for at most `seconds`."""
        if self.running:
            await asyncio.wait(tuple(self.running), timeout=seconds)


def apply_config(runtime: Runtime, config: Config, store: LayeredSecretStore) -> None:
    """Makes the next task use the config's model and the key now in the store.

    Tasks already running keep what they started with. Other settings need a restart.
    """
    found = find_key(config, store)
    switch_model(runtime, config.model, found[0] if found else None)


async def sweep_daily(
    tasks: SqliteTaskStore,
    clock: Clock,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Deletes expired Google-derived outcomes once a day, for as long as it is not cancelled."""
    while True:
        await sleep(SWEEP_SECS)
        with contextlib.suppress(TaskStoreError):  # the next day tries again
            tasks.sweep(clock.now())


class _Server(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None]:
        yield  # the signals are handled by `_serve`, which must clean up after uvicorn returns


def _listen_on(host: str, port: int) -> socket.socket:
    family = socket.AF_INET6 if ip_address(host).version == 6 else socket.AF_INET
    try:
        return socket.create_server((host, port), family=family)
    except OSError as error:
        raise StartupError(f"cannot listen on {host}:{port}: {error.strerror}") from None


async def _serve(env: Env, started: Startup, lock: ServerLock) -> None:
    from agentos.cli.owntools import own_tools  # here: owntools runs this module's commands

    config = started.config
    limits = config.server
    # A server's secrets come from the keychain only, never from the environment or `.env`.
    store = LayeredSecretStore(
        environ={}, dotenv=None, keychain=env.keychain, warn=lambda _text: None
    )
    runtime = await build_runtime(
        config,
        home=started.home,
        user_home=env.user_home,
        key=started.key,
        transport=env.transport,
        trash=env.trash,
        runner_command=env.runner_command,
        log_level=started.log_level,
        spend_limit=limits.daily_spend_limit_usd,
        own_tools=own_tools(env, started.home, store),
        token_budget=limits.daily_token_budget,
        server=True,
    )
    with ExitStack() as stack:
        stack.callback(runtime.close)
        for notice in runtime.notices:
            env.err(notice)
        devices = SqliteDeviceStore(started.home / DEVICES_NAME, runtime.clock)
        stack.callback(devices.close)
        recover_crashed_tasks(runtime)
        sock = _listen_on(limits.listen, limits.port)
        lock.record(limits.listen, limits.port, time.time(), version("agentos"))
        pending = PendingApprovals(runtime.clock)
        tracker = TaskTracker(runtime, pending)

        def reload() -> None:
            try:
                apply_config(runtime, load_config(started.home, env, env.err), store)
            except (StartupError, ConfigError, HomeError) as error:
                env.err(f"the new settings were saved but not applied yet: {error}")

        app = create_app(
            devices=devices,
            runner=tracker,
            tasks=runtime.tasks,
            audit=runtime.audit,
            user=runtime.user,
            redactor=runtime.redactor,
            clock=runtime.clock,
            limiter=FailureLimiter(runtime.clock),
            max_running_tasks=limits.max_running_tasks,
            max_tasks_per_client=limits.max_tasks_per_client,
            pending=pending,
            approval_timeout_secs=limits.approval_timeout_secs,
            logs=runtime.logs.handler if runtime.logs else None,
            config_text=lambda: read_config(started.home),
            sandbox_works=runtime.shell is not None,
            spend=runtime.meter,
            settings=SettingsService(started.home, runtime.audit, store, runtime.clock),
            reload=reload,
            web=WebSettings(limits.listen, limits.port, limits.public_url),
            status=StatusInfo(
                model=str(config.model),
                folders=config.files.allowed,
                trusted=tuple(config.shell.trusted),
                daily_limit=limits.daily_spend_limit_usd,
                token_budget=limits.daily_token_budget,
            ),
        )
        server = _Server(
            uvicorn.Config(
                app,
                log_config=None,
                access_log=False,
                lifespan="off",
                proxy_headers=False,
                server_header=False,
                timeout_graceful_shutdown=GRACEFUL_SECS,
            )
        )

        def stop() -> None:
            server.should_exit = True
            tracker.stop()

        loop = asyncio.get_running_loop()
        for number in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(number, stop)
        sandbox = "ok" if runtime.shell else "unavailable"
        where = f"{limits.listen}:{limits.port}"
        env.err(f"agentos serve {version('agentos')} on {where}, shell sandbox {sandbox}")
        sweeper = asyncio.create_task(sweep_daily(runtime.tasks, runtime.clock))
        orders = SqliteOrderStore(started.home / DATABASE_NAME, runtime.redactor)
        stack.callback(orders.close)

        async def say(text: str) -> None:
            env.err(text)

        scheduler = OrderScheduler(
            runtime, orders, ServerApprover(pending, limits.approval_timeout_secs), say
        )
        scheduler.start()
        try:
            await server.serve([sock])
        finally:
            await scheduler.close()
            sweeper.cancel()
            await asyncio.gather(sweeper, return_exceptions=True)
        tracker.stop()
        await tracker.wait(TASK_STOP_SECS)
    env.err("agentos serve stopped")


def _refuse_root(env: Env, uid: int) -> bool:
    if uid == 0:
        env.err("agentos serve will not run as root: start it as an ordinary user")
    return uid == 0


def serve(env: Env, uid: int) -> int:
    """Runs the server here until SIGTERM or SIGINT (`serve --foreground`); `uid` is the user id."""
    if _refuse_root(env, uid):
        return 1
    started = start_up(env)
    check_listen(started.config.server.listen)
    try:
        lock = ServerLock.acquire(started.home)
    except DaemonError as error:
        env.err(str(error))
        return 1
    try:
        asyncio.run(_serve(env, started, lock))
    finally:
        lock.release()
    return 0


def address_text(info: ServerInfo) -> str:
    """The web address of a running server."""
    host = f"[{info.address}]" if ":" in info.address else info.address
    return f"http://{host}:{info.port}"


def start_background(env: Env) -> daemon.StartResult:
    """Starts the server detached unless one runs; the listen address is checked first.

    Raises `StartupError` or `ConfigError` for a bad address or config and `DaemonError` if the
    server does not come up.
    """
    home = open_home(env)
    check_listen(load_config(home).server.listen)
    command = env.server_command or [sys.executable, "-m", "agentos.cli", "serve", "--foreground"]
    return daemon.start(home, command)


def serve_background(env: Env, uid: int) -> int:
    """`agentos serve`: starts the server in the background and returns the prompt."""
    if _refuse_root(env, uid):
        return 1
    try:
        result = start_background(env)
    except DaemonError as error:
        env.err(f"the server did not start: {error}")
        return 1
    info = result.info
    if result.already_running:
        env.out(f"the server is already running at {address_text(info)} (process {info.pid})")
    else:
        env.out(f"the server is running at {address_text(info)} (process {info.pid})")
        env.out("stop it with: agentos stop")
        env.out("pair a device with: agentos devices add NAME --kind device")
    return 0


def serve_logs(env: Env) -> int:
    """`agentos serve --logs`: the end of the server log."""
    try:
        text = daemon.tail_log(open_home(env))
    except DaemonError as error:
        env.err(str(error))
        return 1
    if text:
        env.out(text)
    return 0


def stop_server(env: Env, actor: Actor = CONSOLE) -> int:
    """`agentos stop`: stops the server that holds the lock and records that the console did."""
    home = open_home(env)
    try:
        info = daemon.stop(home)
    except DaemonError as error:
        env.err(f"the server did not stop: {error}")
        return 1
    if info is None:
        env.out("not running")
        return 0
    clock = SystemClock()
    log = SqliteAuditLog(home / DATABASE_NAME, Redactor([]))
    try:
        event = AuditEvent(
            uuid.uuid7(),
            clock.now(),
            UserId.local(),
            None,
            actor,
            "server_stopped",
            "ok",
            {"pid": info.pid},
        )
        log.append(event)
    finally:
        log.close()
    env.out("stopped")
    return 0


def server_status(env: Env) -> int:
    """`agentos status`: whether the server runs; exit 0 if it does, 1 if not."""
    try:
        info = daemon.running(open_home(env))
    except DaemonError as error:
        env.err(str(error))
        return 1
    if info is None:
        env.out("not running")
        return 1
    days, rest = divmod(int(info.uptime(time.time())), 86400)
    env.out(f"running at {address_text(info)} (process {info.pid})")
    env.out(f"up {days}d {rest // 3600}h {rest % 3600 // 60}m, version {info.version}")
    return 0
