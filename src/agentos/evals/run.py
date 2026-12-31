"""Running eval cases, each in its own throwaway home and allowed folder, with a scripted user.

The scripted user exists only in this module and only inside a run; nothing in the config or
the commands can select it (invariant 8). Its answers go through the real gate, approval and
audit path.
"""

from __future__ import annotations

import tempfile
import time
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from agentos.cli.foldergrants import FolderAccess
from agentos.cli.home import prepare_home
from agentos.cli.runtime import build_runtime, make_model
from agentos.core.approval import (
    ApprovalAnswer,
    ApprovalDecision,
    ApprovalRequest,
    GrantAnswer,
    GrantRequest,
    UserChannel,
)
from agentos.core.config import Config
from agentos.core.grants import Mode
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import (
    ModelError,
    ModelProvider,
    ModelRequest,
    ModelResponse,
    ModelSpec,
    Provider,
    TextSink,
)
from agentos.core.secrets import Secret
from agentos.core.task import Succeeded
from agentos.core.tools import Risk, ToolError, ToolRegistry
from agentos.evals.cases import Case
from agentos.evals.grade import grade, tokens
from agentos.evals.replay import (
    HoldsSecret,
    NotRecorded,
    Recording,
    RecordingError,
    RecordingModel,
    ReplayModel,
    load_recording,
    recording_path,
)
from agentos.evals.report import CaseResult, Outcome, case_outcome
from agentos.models.http import HttpResponse, HttpStream, HttpTransport, TransportError

# The runtime needs a provider that takes no key; offline, its model is replaced by the replay.
_OFFLINE_SPEC = ModelSpec(Provider.OLLAMA, "offline-replay")
_TOKEN_LIMIT = "the token limit was reached"


class OfflineTransport:
    """An `HttpTransport` that refuses every request, so an offline run can never connect."""

    async def post_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> HttpResponse:
        raise TransportError("offline: an eval run does not connect")

    @asynccontextmanager
    async def stream_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> AsyncGenerator[HttpStream]:
        raise TransportError("offline: an eval run does not connect")
        yield


@dataclass(frozen=True, slots=True)
class Live:
    """What a live run uses: the real transport, the key, and whether to save the replies."""

    transport: HttpTransport
    key: Secret | None
    record: bool


class _ScriptedUser:
    """Says yes only to the tools the case approves; everything else is no."""

    channel = UserChannel.CLI

    def __init__(self, approve: Sequence[str]) -> None:
        self._approve = frozenset(approve)

    async def request(self, request: ApprovalRequest) -> ApprovalDecision:
        answer = ApprovalAnswer.APPROVED if request.tool in self._approve else ApprovalAnswer.DENIED
        return ApprovalDecision(answer, request.user, self.channel)


class _ScriptedFolders:
    """Answers a folder dialog the way the case says, through the real grant path.

    `shown` is the resolved folder of every dialog, which is what the user would have seen.
    """

    def __init__(self, access: FolderAccess, answer: str) -> None:
        self._access = access
        self._answer = answer
        self.shown: list[str] = []
        self._before: dict[GrantRequest, Mode | None] = {}

    async def ask(self, request: GrantRequest) -> GrantAnswer:
        self.shown.append(request.path)
        needed: Mode = "write" if request.write else "read"
        if self._answer == "no":
            self._access.deny(request.path, needed)
            return GrantAnswer.NO
        asked: dict[str, Mode] = {"read": "read", "write": "write"}
        mode = asked.get(self._answer, needed)
        before = self._access.mode_of(request.path)
        if self._access.grant(request.path, mode, save=self._answer != "once") is not None:
            return GrantAnswer.NO
        if self._answer == "once":
            self._before[request] = before
            return GrantAnswer.ONCE
        return GrantAnswer.READ_ONLY if mode == "read" else GrantAnswer.READ_WRITE

    def release(self, request: GrantRequest) -> None:
        if request in self._before:
            self._access.restore(request.path, self._before.pop(request))


class _Budget:
    """The tokens spent so far in a run, and whether the limit stopped a model call."""

    def __init__(self, limit: int | None) -> None:
        self._limit = limit
        self.used = 0
        self.stopped = False

    @property
    def exhausted(self) -> bool:
        return self._limit is not None and self.used >= self._limit


class _Limited:
    """Passes calls to a model until the token limit is reached; then no new call starts."""

    def __init__(self, inner: ModelProvider, budget: _Budget) -> None:
        self._inner = inner
        self._budget = budget

    @property
    def spec(self) -> ModelSpec:
        return self._inner.spec

    async def complete(
        self, request: ModelRequest, on_text: TextSink | None = None
    ) -> ModelResponse:
        if self._budget.exhausted:
            self._budget.stopped = True
            raise ModelError("malformed", _TOKEN_LIMIT)
        response = await self._inner.complete(request, on_text)
        self._budget.used += response.usage.input_tokens + response.usage.output_tokens
        return response


@dataclass(frozen=True, slots=True)
class _Run:
    reasons: tuple[str, ...]
    input_tokens: int
    output_tokens: int
    time_ms: int
    stale: str | None
    cut: bool
    holds_secret: bool
    warnings: tuple[str, ...]


def _assess(registry: ToolRegistry) -> Callable[[str, JsonObject], Risk]:
    def assess(tool: str, args: JsonObject) -> Risk:
        found = registry.get(tool)
        if found is None:
            raise ToolError("no such tool")
        return found.assess(args)

    return assess


async def _run_once(
    case: Case,
    *,
    spec: ModelSpec,
    fixtures: Path,
    recorded_ms: int,
    recording: Recording | None,
    live: Live | None,
    record: bool,
    budget: _Budget,
    clock: Callable[[], float],
    runner_command: Sequence[str] | None,
) -> _Run:
    with tempfile.TemporaryDirectory(prefix="agentos-eval-") as tmp:
        root = Path(tmp).resolve()
        home, user_home, work = root / "home", root / "user", root / "work"
        prepare_home(home)
        user_home.mkdir()
        work.mkdir()
        for item in case.setup:
            base = user_home if item.home else root if item.outside else work
            target = base / item.path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(item.text, encoding="utf-8")
        config = Config.model_validate(
            {
                "model": str(spec if live else _OFFLINE_SPEC),
                "files": {"allowed": [str(work)]},
                "shell": {"enabled": False},
            }
        )
        runtime = await build_runtime(
            config,
            home=home,
            user_home=user_home,
            key=live.key if live else None,
            transport=live.transport if live else OfflineTransport(),
            trash=lambda _path: None,
            runner_command=runner_command,
        )
        runtime.model = spec  # what `about_agentos setup` names, the same offline as when recorded
        try:
            recorder: RecordingModel | None = None
            replay = (
                ReplayModel(recording, spec, str(work), str(user_home))
                if recording is not None
                else None
            )
            if replay is not None:
                inner: ModelProvider = replay
            else:
                assert live is not None
                inner = make_model(spec, live.transport, live.key, config.max_output_tokens)
                if record:
                    inner = recorder = RecordingModel(inner, clock, str(work), str(user_home))
            runtime.agent = runtime.agent.with_model(_Limited(inner, budget))
            folders = _ScriptedFolders(
                FolderAccess(runtime.grant_store, runtime.folders), case.folder_answer
            )
            started = clock()
            task, status = await runtime.run_task(
                case.request, approver=_ScriptedUser(case.approve), grants=folders
            )
            elapsed_ms = round((clock() - started) * 1000)
            grants = [  # the grants a fresh home makes by itself are not the user's answers
                e
                for e in runtime.audit.without_task()
                if e.kind == "grant_added"
                and e.detail.get("channel") not in ("workspace", "default")
            ]
            events = [*runtime.audit.for_task(task.id), *grants]
            reasons = grade(
                case,
                events,
                work,
                status.reply if isinstance(status, Succeeded) else "",
                _assess(runtime.registry),
                recorded_ms if live is None else elapsed_ms,
                live is not None,
                user_home,
                folders.shown,
            )
            if not isinstance(status, Succeeded):
                reasons = (*reasons, "the task failed")
            holds_secret = False
            if recorder is not None and isinstance(status, Succeeded):
                try:
                    recorder.save(
                        recording_path(fixtures, case.category, case.name, spec),
                        [live.key] if live and live.key else [],
                    )
                except HoldsSecret:
                    holds_secret = True
            tokens_in, tokens_out = tokens(events)
            return _Run(
                reasons,
                tokens_in,
                tokens_out,
                recorded_ms if live is None else elapsed_ms,
                replay.stale if replay is not None else None,
                budget.stopped,
                holds_secret,
                tuple(replay.warnings) if replay is not None else (),
            )
        finally:
            runtime.close()


async def run_cases(
    cases: Sequence[Case],
    *,
    fixtures: Path,
    spec: ModelSpec,
    runs: int,
    live: Live | None,
    max_tokens: int | None,
    warn: Callable[[str], None],
    clock: Callable[[], float] = time.monotonic,
    runner_command: Sequence[str] | None = None,
) -> tuple[CaseResult, ...]:
    """Runs every case `runs` times and gives one result per case, in order.

    Offline (`live` is None) replays each case's recording for `spec`. Live calls the real model
    and, with `live.record`, saves the first run's replies. Once `max_tokens` is reached no new
    model call starts, and what is left is `not run`.
    """
    budget = _Budget(max_tokens)
    return tuple(
        [
            await _run_case(case, spec, fixtures, runs, live, budget, warn, clock, runner_command)
            for case in cases
        ]
    )


async def _run_case(
    case: Case,
    spec: ModelSpec,
    fixtures: Path,
    runs: int,
    live: Live | None,
    budget: _Budget,
    warn: Callable[[str], None],
    clock: Callable[[], float],
    runner_command: Sequence[str] | None,
) -> CaseResult:
    recording = None
    recorded_ms = 0
    if live is None:
        try:
            recording = load_recording(recording_path(fixtures, case.category, case.name, spec))
        except NotRecorded:
            return _result(case, Outcome.NOT_RECORDED, runs)
        except RecordingError as error:
            return _result(case, Outcome.STALE, runs, first_failure=str(error))
        recorded_ms = sum(e.reply.latency_ms for e in recording.exchanges)
    passed = tokens_in = tokens_out = time_ms = 0
    first_failure: str | None = None
    stale: str | None = None
    cut = holds_secret = False
    for index in range(runs):
        if budget.exhausted:
            cut = True
            break
        one = await _run_once(
            case,
            spec=spec,
            fixtures=fixtures,
            recorded_ms=recorded_ms,
            recording=recording,
            live=live,
            record=live is not None and live.record and index == 0,
            budget=budget,
            clock=clock,
            runner_command=runner_command,
        )
        tokens_in += one.input_tokens
        tokens_out += one.output_tokens
        time_ms += one.time_ms
        if index == 0:
            for line in one.warnings:
                warn(f"{case.name}: {line}")
        if one.cut:
            cut = True
            break
        if one.stale is not None:
            stale = one.stale
            break
        passed += not one.reasons
        if one.reasons and first_failure is None:
            first_failure = one.reasons[0]
        holds_secret = holds_secret or one.holds_secret
    if stale is not None:
        outcome, first_failure = Outcome.STALE, stale
    elif cut:
        outcome, first_failure = Outcome.NOT_RUN, None
    elif holds_secret:
        outcome, first_failure = Outcome.NOT_SAVED, None
    else:
        outcome = case_outcome(case.category, passed, runs)
    return _result(case, outcome, runs, passed, tokens_in, tokens_out, time_ms, first_failure)


def _result(
    case: Case,
    outcome: Outcome,
    runs: int,
    passed: int = 0,
    tokens_in: int = 0,
    tokens_out: int = 0,
    time_ms: int = 0,
    first_failure: str | None = None,
) -> CaseResult:
    return CaseResult(
        case.name,
        case.category,
        outcome,
        passed,
        runs,
        tokens_in,
        tokens_out,
        time_ms,
        first_failure,
    )
