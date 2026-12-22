"""The client for `srt-runner/runner.mjs`: starts it, speaks its protocol and keeps it in check."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from agentos.core.jsonvalue import JsonObject

SRT_VERSION = "0.0.84"  # the only srt version the sandbox rules were checked against
CAPTURE_LIMIT = 1024 * 1024  # most output kept per stream
MAX_LINE_BYTES = 2 * 1024 * 1024  # most the runner may send in one line
MAX_VIOLATIONS = 50
STDERR_TAIL_CHARS = 2000
CHECK_SECS = 30.0
GRACE_SECS = 2.0  # how long a runner gets to finish on its own before it is killed


class RunnerError(Exception):
    """The runner could not be started or checked, or broke the protocol. Nothing ran."""


class _Message(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    v: Literal[1]


class Ready(_Message):
    """What the runner says about itself and srt when it starts."""

    type: Literal["ready"]
    srt_version: str
    platform: str
    ok: bool
    errors: list[str]
    warnings: list[str]


class _Started(_Message):
    type: Literal["started"]
    pid: Annotated[int, Field(gt=1)]  # never 0 or 1, which kill far more than the command


class _Output(_Message):
    type: Literal["output"]
    stream: Literal["stdout", "stderr"]
    text: str


class _AskDomain(_Message):
    type: Literal["ask_domain"]
    request_id: str
    host: str
    port: int | None


class _Violation(_Message):
    type: Literal["violation"]
    line: str


class _Exit(_Message):
    type: Literal["exit"]
    code: int | None
    signal: str | None

    @model_validator(mode="after")
    def _one_way_to_end(self) -> _Exit:
        if (self.code is None) == (self.signal is None):
            raise ValueError("exactly one of code and signal")
        return self


class _Error(_Message):
    type: Literal["error"]
    message: str


_INCOMING = TypeAdapter[Ready | _Started | _Output | _AskDomain | _Violation | _Exit | _Error](
    Annotated[
        Ready | _Started | _Output | _AskDomain | _Violation | _Exit | _Error,
        Field(discriminator="type"),
    ]
)

type DomainAnswerer = Callable[[str, int | None], Awaitable[bool]]


@dataclass(frozen=True, slots=True)
class RunRequest:
    """One command to run: what to run, where, with which environment and sandbox rules."""

    id: str
    command: str
    cwd: str
    env: Mapping[str, str]
    config: JsonObject


@dataclass(frozen=True, slots=True)
class RunReport:
    """How a run ended. `code` and `signal` are both None if it timed out."""

    code: int | None
    signal: str | None
    stdout: str
    stderr: str
    dropped: int  # bytes of output not kept because of the capture limit
    violations: tuple[str, ...]
    blocked: tuple[str, ...]  # `host:port` the command asked for and was refused
    timed_out: bool


@dataclass(slots=True)
class _State:
    """What a run has produced so far, kept outside the run so a timeout can still report it."""

    capture_limit: int
    pid: int | None = None
    kept: dict[str, list[str]] = field(default_factory=lambda: {"stdout": [], "stderr": []})
    sizes: dict[str, int] = field(default_factory=lambda: {"stdout": 0, "stderr": 0})
    dropped: int = 0
    violations: list[str] = field(default_factory=list[str])
    blocked: list[str] = field(default_factory=list[str])
    ended: _Exit | None = None

    def add_output(self, stream: str, text: str) -> None:
        data = text.encode()
        room = self.capture_limit - self.sizes[stream]
        if len(data) > room:
            data, self.dropped = data[:room], self.dropped + len(data) - room
        self.sizes[stream] += len(data)
        self.kept[stream].append(data.decode(errors="ignore"))

    def report(self, timed_out: bool) -> RunReport:
        ended = self.ended
        return RunReport(
            code=ended.code if ended else None,
            signal=ended.signal if ended else None,
            stdout="".join(self.kept["stdout"]),
            stderr="".join(self.kept["stderr"]),
            dropped=self.dropped,
            violations=tuple(self.violations),
            blocked=tuple(self.blocked),
            timed_out=timed_out,
        )


def clean(text: str, limit: int = 300) -> str:
    """Text from outside, safe to show: control characters become spaces, and it is cut short."""
    return "".join(" " if ord(c) < 32 or ord(c) == 127 else c for c in text)[:limit].strip()


class _Running:
    """One started runner process: its pipes, its stderr tail and how to stop it."""

    def __init__(self, process: asyncio.subprocess.Process, grace_secs: float) -> None:
        self.process = process
        self._grace_secs = grace_secs
        self._tail = ""
        self._drain_task = asyncio.create_task(self._drain())

    async def _drain(self) -> None:
        assert self.process.stderr is not None
        while chunk := await self.process.stderr.read(65536):
            self._tail = (self._tail + chunk.decode(errors="replace"))[-STDERR_TAIL_CHARS:]

    def explain(self, problem: str) -> str:
        return f"{problem}: {clean(self._tail)}" if self._tail.strip() else problem

    async def read(self) -> _Message:
        assert self.process.stdout is not None
        try:
            line = await self.process.stdout.readline()
        except ValueError:
            raise RunnerError("the runner sent a line that is too long") from None
        if not line:
            raise RunnerError(self.explain("the runner ended without finishing"))
        try:
            return _INCOMING.validate_json(line)
        except ValidationError:
            raise RunnerError("the runner sent a message that was not understood") from None

    async def send(self, message: JsonObject) -> None:
        assert self.process.stdin is not None
        try:
            self.process.stdin.write(json.dumps({"v": 1, **message}).encode() + b"\n")
            await self.process.stdin.drain()
        except BrokenPipeError, ConnectionResetError:
            raise RunnerError(self.explain("the runner stopped listening")) from None

    def kill_groups(self, command_pid: int | None) -> None:
        """Kills the command's own process group and the runner's."""
        for group in (command_pid, self.process.pid):
            if group is not None and group > 1:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(group, signal.SIGKILL)

    async def finish(self, command_pid: int | None) -> None:
        """Stops everything, leaving the runner a moment to tidy up first.

        Closing its input makes it kill any command it started, even one whose pid has not
        reached us yet; after a normal end it is finishing anyway.
        """
        if command_pid is not None and command_pid > 1:  # anything the command left behind
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(command_pid, signal.SIGKILL)
        if self.process.stdin is not None:
            self.process.stdin.close()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.process.wait(), self._grace_secs)
        self.kill_groups(command_pid)
        await self.process.wait()
        self._drain_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._drain_task


def _unclocked(limit: asyncio.Timeout, answer: DomainAnswerer) -> DomainAnswerer:
    """`answer`, but the command's time limit stands still while it waits for the user."""

    async def wait(host: str, port: int | None) -> bool:
        deadline = limit.when()
        began = asyncio.get_running_loop().time()
        limit.reschedule(None)
        try:
            return await answer(host, port)
        finally:
            if deadline is not None:
                limit.reschedule(deadline + asyncio.get_running_loop().time() - began)

    return wait


class RunnerClient:
    """Starts one runner process per run, or per startup check."""

    def __init__(
        self, command: Sequence[str], env: Mapping[str, str], *, grace_secs: float = GRACE_SECS
    ) -> None:
        self._command = tuple(command)
        self._env = dict(env)
        self._grace_secs = grace_secs

    async def _start(self, *extra: str) -> _Running:
        try:
            process = await asyncio.create_subprocess_exec(
                *self._command,
                *extra,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=self._env,
                start_new_session=True,  # its own process group, so it can be killed whole
                limit=MAX_LINE_BYTES,
            )
        except FileNotFoundError:
            raise RunnerError("the runner program was not found (is node installed?)") from None
        except OSError as error:
            raise RunnerError(f"the runner could not be started ({type(error).__name__})") from None
        return _Running(process, self._grace_secs)

    async def check(self) -> Ready:
        """Starts the runner in check mode; raises `RunnerError` unless it is srt 0.0.84 and fit."""
        running = await self._start("--check")
        try:
            async with asyncio.timeout(CHECK_SECS):
                message = await running.read()
        except TimeoutError:
            raise RunnerError("the runner did not answer the startup check in time") from None
        finally:
            await running.finish(None)
        if not isinstance(message, Ready):
            raise RunnerError("the runner did not start with a ready message")
        if not message.ok:
            reasons = "; ".join(clean(error) for error in message.errors)
            raise RunnerError(f"srt cannot run here: {reasons}")
        if message.srt_version != SRT_VERSION:
            raise RunnerError(
                f"srt {clean(message.srt_version, 40)} is installed but {SRT_VERSION} is required"
            )
        return message

    async def run(
        self,
        request: RunRequest,
        *,
        timeout: float,
        on_domain: DomainAnswerer,
        capture_limit: int = CAPTURE_LIMIT,
    ) -> RunReport:
        """Runs the command; raises `RunnerError` if the runner misbehaves, killing it first."""
        running = await self._start()
        state = _State(capture_limit)
        timed_out = False
        try:
            async with asyncio.timeout(timeout) as limit:
                await self._drive(running, state, request, _unclocked(limit, on_domain))
        except TimeoutError:
            timed_out = True
        finally:
            await running.finish(state.pid)
        return state.report(timed_out)

    async def _drive(
        self, running: _Running, state: _State, request: RunRequest, on_domain: DomainAnswerer
    ) -> None:
        ready = await running.read()
        if not isinstance(ready, Ready) or not ready.ok:
            raise RunnerError("the runner did not start with a ready message")
        await running.send(
            {
                "type": "run",
                "id": request.id,
                "command": request.command,
                "cwd": request.cwd,
                "env": dict(request.env),
                "config": request.config,
            }
        )
        while state.ended is None:
            match await running.read():
                case _Started(pid=pid):
                    state.pid = pid
                case _Output(stream=stream, text=text):
                    state.add_output(stream, text)
                case _Violation(line=line):
                    if len(state.violations) < MAX_VIOLATIONS:
                        state.violations.append(clean(line, 500))
                case _AskDomain(request_id=request_id, host=host, port=port):
                    allowed = await on_domain(host, port)
                    if not allowed:
                        state.blocked.append(host if port is None else f"{host}:{port}")
                    await running.send(
                        {"type": "domain_answer", "request_id": request_id, "allow": allowed}
                    )
                case _Exit() as ended:
                    state.ended = ended
                case _Error(message=message):
                    raise RunnerError(f"the runner reported an error: {clean(message)}")
                case _:
                    raise RunnerError("the runner sent a message it should not have sent")
