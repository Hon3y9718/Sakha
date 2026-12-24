"""Builds everything a run needs from the config: model, tools, stores and the agent."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from agentos.cli.errors import StartupError
from agentos.cli.logs import LogTable, open_logs
from agentos.cli.secrets import LayeredSecretStore
from agentos.core.agent import SYSTEM_PROMPT, AgentContext, ToolLoopAgent
from agentos.core.approval import Approver
from agentos.core.audit import AuditError
from agentos.core.config import Config, default_secret_name
from agentos.core.gate import PermissionGate
from agentos.core.ids import UserId
from agentos.core.models import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    Message,
    ModelProvider,
    ModelSpec,
    Provider,
)
from agentos.core.prompt import ProjectNote, system_prompt
from agentos.core.reporter import IGNORE, Reporter
from agentos.core.secrets import Redactor, Secret, SecretError, SecretNotFoundError
from agentos.core.task import (
    Channel,
    Failed,
    Origin,
    Task,
    TaskStatus,
    TaskStoreError,
    UserCommand,
)
from agentos.core.time import Clock, SystemClock
from agentos.core.tools import ToolError, ToolRegistry
from agentos.models.anthropic import AnthropicModel
from agentos.models.gemini import GeminiModel
from agentos.models.http import HttpTransport
from agentos.models.openai_compatible import OpenAiCompatibleModel
from agentos.store.audit import SqliteAuditLog
from agentos.store.tasks import SqliteTaskStore
from agentos.tools.files import ListDirTool, ReadFileTool
from agentos.tools.folders import AllowedFolders
from agentos.tools.notes import load_notes
from agentos.tools.runner import RunnerError
from agentos.tools.search import GlobTool, SearchTool
from agentos.tools.shell import ShellTool, start_shell
from agentos.tools.writes import DeleteFileTool, EditFileTool, Trash, WriteFileTool

DATABASE_NAME = "agentos.db"
FROM_CHAT = UserCommand(Channel.CLI)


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


def switch_model(runtime: Runtime, spec: ModelSpec, key: Secret | None) -> None:
    """Makes the next task use `spec`; the key is hidden from now on in everything recorded."""
    if key is not None:
        runtime.redactor.add(key)
    runtime.agent = runtime.agent.with_model(
        make_model(spec, runtime.transport, key, runtime.max_output_tokens)
    )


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

    async def run_task(
        self,
        text: str,
        *,
        approver: Approver,
        reporter: Reporter = IGNORE,
        history: Sequence[Message] = (),
        stream_text: bool = False,
        origin: Origin = FROM_CHAT,
    ) -> tuple[Task, TaskStatus]:
        """Records the task, runs it and records how it ended, whichever way that was.

        Raises `TaskError` for text that cannot be a task and `TaskStoreError` if it cannot be
        recorded; in both cases nothing has run.
        """
        task = Task.new(self.user, origin, text, self.clock)
        self.tasks.insert(task)
        status: TaskStatus = Failed("stopped unexpectedly")
        try:
            ctx = AgentContext(
                approver,
                self.audit,
                self.clock,
                self.redactor,
                reporter,
                stream_text=stream_text,
            )
            status = await self.agent.run(task, history, ctx)
        finally:
            self.tasks.finish(task.finish(status, self.clock))
        return task, status

    def close(self) -> None:
        """Closes the stores and the folders."""
        if self.logs is not None:
            self.logs.close()
        self.audit.close()
        self.tasks.close()
        self.folders.close()


def _allowed_folders(config: Config, home: Path, user_home: Path) -> AllowedFolders:
    paths = [
        user_home / name[2:] if name.startswith("~/") else Path(name)
        for name in config.files.allowed
    ]
    try:
        return AllowedFolders(paths, user_home, home)
    except ToolError as error:
        raise StartupError(str(error)) from None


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
) -> Runtime:
    """Opens the stores, the model and the tools. Raises `StartupError` saying what is wrong."""
    redactor = Redactor([key] if key else [])
    folders = _allowed_folders(config, home, user_home)
    notices: list[str] = []
    shell: ShellTool | None = None
    registry = ToolRegistry()
    if config.files.allowed:
        for tool in (
            ListDirTool(folders),
            ReadFileTool(folders, config.files.max_read_bytes),
            WriteFileTool(folders),
            EditFileTool(folders, config.files.max_read_bytes),
            GlobTool(folders),
            SearchTool(folders, config.files.max_read_bytes),
            DeleteFileTool(folders, trash),
        ):
            registry.register(tool)
    else:
        notices.append(
            "No folder is allowed yet, so the file tools are off. "
            "Add one under [files] allowed in config.toml."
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
    try:
        audit = SqliteAuditLog(home / DATABASE_NAME, redactor)
        tasks = SqliteTaskStore(home / DATABASE_NAME, redactor)
    except (AuditError, TaskStoreError) as error:
        folders.close()
        raise StartupError(f"cannot open the records: {error}") from None
    clock = SystemClock()
    logs, log_notice = open_logs(home / DATABASE_NAME, redactor, log_level, clock.now())
    if log_notice is not None:
        notices.append(log_notice)
    notes = load_notes(folders)
    agent = ToolLoopAgent(
        make_model(config.model, transport, key, config.max_output_tokens),
        registry,
        PermissionGate(config.policy),
        config.max_steps,
        system_prompt=system_prompt(SYSTEM_PROMPT, notes),
    )
    return Runtime(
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
    )
