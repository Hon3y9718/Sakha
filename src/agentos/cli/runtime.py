"""Builds everything a run needs from the config: model, tools, stores and the agent."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import httpx

from agentos.cli.catalogue import about_text, setup_text, web_summary
from agentos.cli.conversation import MAX_MESSAGES
from agentos.cli.defaultreads import apply_default_reads, default_notice
from agentos.cli.errors import StartupError
from agentos.cli.logs import LogTable, open_logs
from agentos.cli.secrets import LayeredSecretStore
from agentos.cli.workspace import CHANNEL, ensure_workspace
from agentos.core.agent import SYSTEM_PROMPT, AgentContext, ToolLoopAgent, untrusted
from agentos.core.approval import Approver, GrantAsker, QuestionAsker
from agentos.core.audit import AuditError, AuditEvent, AuditLog
from agentos.core.config import (
    Config,
    OrdersConfig,
    PolicyConfig,
    ServerConfig,
    SkillsConfig,
    default_secret_name,
)
from agentos.core.gate import Allow, GateDecision, PermissionGate, Reject
from agentos.core.google import derived_source
from agentos.core.grants import Grant
from agentos.core.ids import UserId
from agentos.core.models import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    AssistantMessage,
    Message,
    ModelProvider,
    ModelRequest,
    ModelResponse,
    ModelSpec,
    Provider,
    TextPart,
    TextSink,
    ToolCall,
    Usage,
    UserMessage,
)
from agentos.core.pricing import DAY_MS, SpendMeter
from agentos.core.prompt import ABOUT_AGENTOS, ProjectNote, connector_line, system_prompt
from agentos.core.reporter import IGNORE, Reporter
from agentos.core.secrets import Redactor, Secret, SecretError, SecretNotFoundError, SecretStore
from agentos.core.task import (
    Channel,
    Failed,
    Origin,
    Task,
    TaskStatus,
    TaskStoreError,
    UserCommand,
)
from agentos.core.time import Clock, SystemClock, Timestamp
from agentos.core.tools import Refused, Tool, ToolError, ToolRegistry, user_display
from agentos.models.anthropic import AnthropicModel
from agentos.models.gemini import GeminiModel
from agentos.models.http import HttpTransport
from agentos.models.openai_compatible import OpenAiCompatibleModel
from agentos.skills.catalogue import Catalogue, build_catalogue, count_loads
from agentos.skills.library import FoundSkill, find
from agentos.skills.lock import LockError
from agentos.store.audit import SqliteAuditLog
from agentos.store.connectors import SqliteConnectorStore
from agentos.store.grants import GrantStore
from agentos.store.logs import LogStoreError
from agentos.store.tasks import SqliteTaskStore
from agentos.tools.about import AboutTool
from agentos.tools.files import ListDirTool, ReadFileTool
from agentos.tools.folderaccess import RequestFolderAccessTool
from agentos.tools.folders import AllowedFolders
from agentos.tools.mcp import ConnectorTool
from agentos.tools.mcpservers import ServerManager, ServerRegistry
from agentos.tools.notes import load_notes
from agentos.tools.runner import RunnerClient, RunnerError
from agentos.tools.search import GlobTool, SearchTool
from agentos.tools.shell import ShellTool, loaded_skill_folders, start_shell
from agentos.tools.skilltool import ProposeSkillTool, UseSkillTool
from agentos.tools.writes import DeleteFileTool, EditFileTool, Trash, WriteFileTool

DATABASE_NAME = "agentos.db"
FROM_CHAT = UserCommand(Channel.CLI)
LOAD_COUNT_TASKS = 200  # how many recent tasks the skill load counts look back over


def _note_skill_folder(folder: Path) -> None:
    """Remembers a loaded skill's folder for the shell sandbox, for the rest of this task."""
    opened = loaded_skill_folders.get()
    if opened is not None:
        opened.add(folder)


def key_name(config: Config) -> str | None:
    """The name the model's API key goes by, or None for a provider that needs none."""
    provider = config.model.provider
    if provider is Provider.OLLAMA:
        return None
    return config.secrets.get(provider) or default_secret_name(provider)


def find_key(config: Config, store: LayeredSecretStore) -> tuple[Secret, str] | None:
    """The key and where it came from; None if the provider needs none. Raises `StartupError`."""
    name = key_name(config)
    if name is None:
        return None
    try:
        return store.lookup(name)
    except SecretNotFoundError:
        raise StartupError(
            f"{name} was not found. Run `agentos keys` to add it, or set it in the environment."
        ) from None
    except SecretError as error:
        raise StartupError(str(error)) from None


def make_model(
    spec: ModelSpec,
    transport: HttpTransport,
    key: Secret | None,
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
) -> ModelProvider:
    """The adapter for the model's provider, asking for replies of at most `max_output_tokens`."""
    match spec.provider:
        case Provider.ANTHROPIC | Provider.GEMINI:
            if key is None:
                raise StartupError(f"{spec.provider.value} needs an API key")
            adapter = AnthropicModel if spec.provider is Provider.ANTHROPIC else GeminiModel
            return adapter(spec, transport, key, max_output_tokens)
        case _:
            return OpenAiCompatibleModel(spec, transport, key, max_output_tokens)


class _TypedGate(PermissionGate):
    """Lets a `!` line through unless the shell refuses it: typing the line was the approval."""

    def __init__(self, shell: ShellTool) -> None:
        super().__init__(PolicyConfig())
        self._shell = shell

    def decide(self, registry: ToolRegistry, call: ToolCall) -> GateDecision:
        risk = self._shell.assess(call.args)
        return Reject(risk.reason) if isinstance(risk, Refused) else Allow()


class _TypedCommand:
    """Stands in for the model on a `!` line: it asks for the typed command once, then stops."""

    spec = ModelSpec(Provider.OLLAMA, "typed-by-user")

    def __init__(self, command: str) -> None:
        self._calls: tuple[ToolCall, ...] = (ToolCall("typed", "shell", {"command": command}),)

    async def complete(
        self, request: ModelRequest, on_text: TextSink | None = None
    ) -> ModelResponse:
        calls, self._calls = self._calls, ()
        return ModelResponse(calls, Usage(0, 0))


def typed_shell_result(events: Sequence[AuditEvent]) -> tuple[bool, str]:
    """Whether a `!` task's command ran, and what it printed or why it was refused."""
    for event in events:
        detail = event.detail
        if event.kind == "tool_returned":
            return True, str(detail.get("output", detail.get("error", "")))
        if event.kind == "tool_rejected":
            return False, str(detail.get("reason", ""))
    return False, ""


def share_output(history: Sequence[Message], command: str, output: str) -> tuple[Message, ...]:
    """`history` plus the output of a `!` command, as untrusted data, trimmed to the newest."""
    note = f"I ran `!{command}` myself in the shell. Its output:\n{untrusted(output)}"
    kept = (*history, UserMessage(note), AssistantMessage((TextPart("Noted."),)))
    while len(kept) > MAX_MESSAGES:
        kept = kept[2:]
    return kept


def switch_model(runtime: Runtime, spec: ModelSpec, key: Secret | None) -> None:
    """Makes the next task use `spec`; the key is hidden from now on in everything recorded."""
    if key is not None:
        runtime.redactor.add(key)
    runtime.model = spec
    runtime.key_set = key is not None or spec.provider is Provider.OLLAMA
    runtime.agent = runtime.agent.with_model(
        make_model(spec, runtime.transport, key, runtime.max_output_tokens)
    )


@dataclass(frozen=True, slots=True)
class GitSandbox:
    """What a clone needs: the shell's runner, the PATH git is found on, the user's home."""

    runner: RunnerClient
    path: str
    home: Path


@dataclass(slots=True)
class Runtime:
    """A started AgentOS: the agent, its stores and what was set up on the way."""

    agent: ToolLoopAgent
    audit: SqliteAuditLog
    tasks: SqliteTaskStore
    folders: AllowedFolders
    redactor: Redactor
    clock: Clock
    tool_names: tuple[str, ...]
    notices: tuple[str, ...]
    user: UserId
    shell: ShellTool | None
    transport: HttpTransport
    logs: LogTable | None
    max_output_tokens: int
    notes: tuple[ProjectNote, ...]
    trash: Trash
    home: Path
    skills: SkillsConfig
    model: ModelSpec  # what the next task asks; /status and about_agentos show it
    allowed: tuple[str, ...]  # the allowed folders as configured
    key_set: bool
    grant_store: GrantStore
    user_home: Path
    registry: ServerRegistry
    skills_session: tuple[str, ...] | None = None  # the `/skills use` list, None when not set
    skill_transport: httpx.AsyncBaseTransport | None = None  # None: the real network
    git: GitSandbox | None = None  # how to clone inside the shell's sandbox; None: shell is off
    meter: SpendMeter | None = None  # counts what model calls cost; the server's holds the limit
    orders: OrdersConfig = field(default_factory=OrdersConfig)
    server: ServerConfig = field(default_factory=ServerConfig)
    findings: Callable[[], list[str]] | None = None  # the doctor's lines, set by the chat
    always_yes: dict[str, str | None] = field(default_factory=dict[str, str | None])  # this session
    servers: ServerManager | None = None  # the outside servers of this chat, once started
    connector_store: SqliteConnectorStore | None = None

    def setup(self) -> str:
        """What `/status` and `about_agentos setup` say about the setup, as it is now."""
        text = setup_text(
            model=str(self.model),
            key_set=self.key_set,
            folders=self.allowed,
            tools_on=self.tool_names,
        )
        if self.findings is None:
            return text
        return "\n".join([text, "Checks:", *(self.findings() or ["no problems found"])])

    def found_skills(self) -> tuple[FoundSkill, ...]:
        """Every skill, checked now; raises `LockError` if the lock file is damaged."""
        return find(self.home, [Path(folder) for folder in self.skills.folders])

    def skill_loads(self) -> dict[str, int]:
        """How often the agent loaded each skill, counted from the audit log of recent tasks."""
        events = (
            event
            for task in self.tasks.recent(self.user, LOAD_COUNT_TASKS)
            for event in self.audit.for_task(task.id)
        )
        return count_loads(events)

    def catalogue(self) -> Catalogue:
        """The skills catalogue the agent's next task starts with (empty if none can be offered)."""
        try:
            found = self.found_skills()
        except LockError:
            return Catalogue("", 0)
        return build_catalogue(
            found,
            only=self.skills.only,
            session=self.skills_session,
            loads=self.skill_loads(),
            catalogue_chars=self.skills.catalogue_chars,
            description_chars=self.skills.description_chars,
        )

    async def run_task(
        self,
        text: str,
        *,
        approver: Approver,
        reporter: Reporter = IGNORE,
        history: Sequence[Message] = (),
        stream_text: bool = False,
        grants: GrantAsker | None = None,
        questions: QuestionAsker | None = None,
        origin: Origin = FROM_CHAT,
        approval_timeout_secs: float | None = None,
        show: Callable[[str], None] | None = None,
    ) -> tuple[Task, TaskStatus]:
        """Records the task, runs it and records how it ended, whichever way that was.

        Raises `TaskError` for text that cannot be a task and `TaskStoreError` if it cannot be
        recorded; in both cases nothing has run.
        """

        async def work(task: Task) -> TaskStatus:
            base = f"{SYSTEM_PROMPT}\n\n{ABOUT_AGENTOS}\n\n{web_summary(self.server)}"
            if self.servers is not None:
                base += f"\n\n{connector_line(self.servers.deleted_tools())}"
            agent = self.agent.with_system_prompt(
                system_prompt(base, self.notes, self.catalogue().text)
            )
            ctx = AgentContext(
                approver,
                self.audit,
                self.clock,
                self.redactor,
                reporter,
                stream_text=stream_text,
                approval_timeout_secs=approval_timeout_secs,
                grants=grants,
                questions=questions,
                always_yes=self.always_yes,
            )
            opened = loaded_skill_folders.set(set())
            displayed = user_display.set(show)
            try:
                return await agent.run(task, history, ctx)
            finally:
                user_display.reset(displayed)
                loaded_skill_folders.reset(opened)

        return await self._tracked(text, work, origin)

    async def run_typed_shell(
        self, command: str, *, approver: Approver, reporter: Reporter = IGNORE
    ) -> tuple[Task, TaskStatus]:
        """Runs a command the user typed after `!` as a task of its own, through the shell tool.

        Typing it is the approval for everything the shell would ask about; what it refuses, and
        a blocked address, are decided as for the agent. Needs the shell to be on.
        """
        shell = self.shell
        assert shell is not None  # the caller says the shell is off before getting here
        registry = ToolRegistry()
        registry.register(shell)
        agent = ToolLoopAgent(
            _TypedCommand(command), registry, _TypedGate(shell), 2, "typed-by-user"
        )
        ctx = AgentContext(approver, self.audit, self.clock, self.redactor, reporter)
        return await self._tracked(f"!{command}", lambda task: agent.run(task, (), ctx))

    async def _tracked(
        self, text: str, work: Callable[[Task], Awaitable[TaskStatus]], origin: Origin = FROM_CHAT
    ) -> tuple[Task, TaskStatus]:
        task = Task.new(self.user, origin, text, self.clock)
        self.tasks.insert(task)
        status: TaskStatus = Failed("stopped unexpectedly")
        try:
            status = await work(task)
        finally:
            self.tasks.finish(task.finish(status, self.clock))
            self._mark_google(task)
        return task, status

    def _mark_google(self, task: Task) -> None:
        """Tags the task's outcome with the first Google server whose tool it used, if any."""
        for event in self.audit.for_task(task.id):
            if event.kind != "tool_returned" or event.outcome != "ok":
                continue
            tool = self.registry.get(str(event.detail["tool"]))
            if isinstance(tool, ConnectorTool) and tool.google_host is not None:
                self.tasks.mark_derived(task.id, derived_source(tool.google_host))
                return

    def close(self) -> None:
        """Closes the stores and the folders."""
        if self.logs is not None:
            self.logs.close()
        if self.connector_store is not None:
            self.connector_store.close()
        self.audit.close()
        self.tasks.close()
        self.folders.close()

    async def start_connectors(self, config: Config, secrets: SecretStore) -> None:
        """Starts the enabled outside servers and offers their confirmed tools.

        The notices say what was left out. With none enabled nothing starts.
        """
        enabled = {n: s for n, s in config.connectors.mcp.items() if s.enabled}
        if not enabled:
            return
        store = SqliteConnectorStore(self.home / DATABASE_NAME, self.clock, self.user, self.audit)
        self.connector_store = store
        sandbox = self.git  # the shell's runner and path; None when the shell is off
        manager = ServerManager(
            enabled,
            home=self.home,
            user_home=str(self.user_home),
            runner=sandbox.runner if sandbox else None,
            path=sandbox.path if sandbox else "",
            read_only=config.shell.read_only,
            domain_secs=config.shell.domain_approval_timeout_secs,
            policy=config.policy,
            secrets=secrets,
            store=store,
            audit=self.audit,
            clock=self.clock,
            redactor=self.redactor,
            registry=self.registry,
        )
        self.servers = manager
        self.notices = (*self.notices, *await manager.start())
        self.tool_names = tuple(sorted(self.registry.names()))

    async def refresh_connector(self, name: str) -> list[str]:
        """Checks one server's tools again (after the user reviewed them); returns the notices."""
        assert self.servers is not None  # the commands only offer this when servers are on
        notices = await self.servers.refresh(name)
        self.tool_names = tuple(sorted(self.registry.names()))
        return notices

    async def kill_connectors(self) -> None:
        """The kill switch: stops every server and keeps their tools away for the session."""
        assert self.servers is not None  # the commands only offer this when servers are on
        await self.servers.kill()
        self.tool_names = tuple(sorted(self.registry.names()))

    async def stop_connectors(self) -> None:
        """Stops every outside server; safe to call when none started."""
        if self.servers is not None:
            await self.servers.stop()


def _allowed_folders(
    config: Config, home: Path, user_home: Path, grants: Sequence[Grant], *, server: bool
) -> tuple[AllowedFolders, list[str]]:
    """The folders the file tools may use, and a warning if `[access] scope` is set but unused."""
    scope = config.access.scope
    notes: list[str] = []
    if not server:
        if scope is not None:
            notes.append("[access] scope is only used by `agentos serve`, so it is ignored here.")
        scope = None
    elif scope is None:
        scope = "home"

    def expand(name: str) -> Path:
        return user_home / name[2:] if name.startswith("~/") else Path(name)

    try:
        folders = AllowedFolders(
            [expand(name) for name in config.files.allowed],
            user_home,
            home,
            grants,
            home_wide=scope == "home",
        )
    except ToolError as error:
        raise StartupError(str(error)) from None
    for name in scope if isinstance(scope, tuple) else ():
        try:
            folders.add(expand(name), "write")
        except ToolError as error:
            folders.close()
            raise StartupError(f"[access] scope: {error}") from None
    return folders, notes


def _used_today(logs: LogTable | None, now: Timestamp) -> tuple[Decimal, int]:
    """What the log says was spent and how many tokens were used since the UTC day began."""
    if logs is None:
        return Decimal(0), 0
    midnight = Timestamp(now.millis - now.millis % DAY_MS)
    try:
        return logs.handler.spend_since(midnight), logs.handler.tokens_since(midnight)
    except LogStoreError as error:
        raise StartupError(f"cannot read today's spend: {error}") from None


# Makes the chat tools for AgentOS's own jobs once the audit log and clock exist (see owntools).
type OwnTools = Callable[[AuditLog, Clock], tuple[Tool, ...]]


async def build_runtime(
    config: Config,
    *,
    home: Path,
    user_home: Path,
    key: Secret | None,
    transport: HttpTransport,
    trash: Trash,
    runner_command: Sequence[str] | None = None,
    log_level: int = logging.INFO,
    spend_limit: Decimal | None = None,
    own_tools: OwnTools | None = None,
    token_budget: int | None = None,
    server: bool = False,
) -> Runtime:
    """Opens the stores, the model and the tools. Raises `StartupError` saying what is wrong.

    With a `spend_limit` or a `token_budget`, model calls stop once today's spend or tokens (counted
    from the log, so a restart does not reset them) reach it. With `server`, `[access] scope`
    applies: the whole home folder by default.
    """
    redactor = Redactor([key] if key else [])
    notices: list[str] = []
    clock = SystemClock()
    try:
        audit = SqliteAuditLog(home / DATABASE_NAME, redactor)
        tasks = SqliteTaskStore(home / DATABASE_NAME, redactor, clock)
        tasks.sweep(clock.now())  # data derived from Google is deleted once its 30 days are over
    except (AuditError, TaskStoreError) as error:
        raise StartupError(f"cannot open the records: {error}") from None
    grant_store = GrantStore(
        home, user_home=user_home, user=UserId.local(), clock=clock, audit=audit
    )
    saved, warnings = grant_store.load()
    notices.extend(warnings)
    workspace, problems = ensure_workspace(grant_store, home, user_home)
    notices.extend(problems)
    if workspace is not None:
        saved.append(workspace)
    narrowed = server and config.access.scope not in (
        None,
        "home",
    )  # a narrowed server has no extras
    defaults, problems = ([], []) if narrowed else apply_default_reads(grant_store, home, user_home)
    notices.extend((*problems, *default_notice(defaults)))
    saved.extend(defaults)
    saved.sort(
        key=lambda grant: grant.channel != CHANNEL
    )  # a relative path starts in the workspace
    try:
        folders, scope_notes = _allowed_folders(config, home, user_home, saved, server=server)
        notices.extend(scope_notes)
    except StartupError:
        audit.close()
        tasks.close()
        raise
    shell: ShellTool | None = None
    registry = ServerRegistry()

    for tool in (
        ListDirTool(folders),
        ReadFileTool(folders, config.files.max_read_bytes),
        WriteFileTool(folders),
        EditFileTool(folders, config.files.max_read_bytes),
        GlobTool(folders),
        SearchTool(folders, config.files.max_read_bytes),
        DeleteFileTool(folders, trash),
        RequestFolderAccessTool(folders),
    ):
        registry.register(tool)
    if not folders.paths:
        notices.append(
            "No folder is allowed yet, so file and shell calls are refused. Allow one with "
            "/folders, or under [files] allowed in config.toml."
        )
    if config.shell.enabled:
        try:
            started = await start_shell(
                folders,
                config.shell,
                home=user_home,
                agentos_home=home,
                runner_command=runner_command,
            )
        except RunnerError as error:
            notices.append(f"The shell tool is off: {error}")
        else:
            shell = started
            registry.register(shell)
    logs, log_notice = open_logs(home / DATABASE_NAME, redactor, log_level, clock.now())
    if log_notice is not None:
        notices.append(log_notice)
    notes = load_notes(folders)
    spent, tokens = _used_today(logs, clock.now())
    meter = SpendMeter(config.prices, spend_limit, clock, spent, token_budget, tokens)
    runtime: Runtime | None = None
    registry.register(
        UseSkillTool(
            home,
            [Path(folder) for folder in config.skills.folders],
            config.skills.only,
            lambda: runtime.skills_session if runtime else None,
            config.files.max_read_bytes,
            _note_skill_folder,
        )
    )
    registry.register(ProposeSkillTool(home))
    registry.register(
        AboutTool(
            lambda topic: about_text(
                topic, runtime.setup() if runtime else "", server=config.server
            )
        )
    )
    for own in own_tools(audit, clock) if own_tools else ():
        registry.register(own)
    agent = ToolLoopAgent(
        make_model(config.model, transport, key, config.max_output_tokens),
        registry,
        PermissionGate(config.policy, folders),
        config.max_steps,
        meter=meter,
    )
    runtime = Runtime(
        agent,
        audit,
        tasks,
        folders,
        redactor,
        clock,
        tuple(sorted(registry.names())),
        tuple(notices),
        UserId.local(),
        shell,
        transport,
        logs,
        config.max_output_tokens,
        notes,
        trash,
        home,
        config.skills,
        config.model,
        tuple(config.files.allowed),
        key is not None or key_name(config) is None,
        grant_store,
        user_home,
        registry,
        git=GitSandbox(shell.runner, shell.path, user_home) if shell else None,
        meter=meter,
        orders=config.orders,
        server=config.server,
    )
    return runtime
