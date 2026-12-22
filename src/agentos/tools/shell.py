"""The shell tool: runs one command at a time inside the srt sandbox, after the user approves."""

from __future__ import annotations

import os
import shutil
import tempfile
import uuid
from collections.abc import Sequence
from pathlib import Path

from agentos.core.config import ShellConfig
from agentos.core.jsonvalue import JsonObject
from agentos.core.tools import BuiltIn, Refused, Risk, Risky, ToolError, ToolOutput, ToolSource
from agentos.tools.folders import AllowedFolders
from agentos.tools.runner import RunnerClient, RunnerError, RunReport, RunRequest

MAX_COMMAND_CHARS = 20000
LANG = "en_US.UTF-8"
# Names the file tools never touch (docs/PLAN.md, FILE 3 and 10), as srt path patterns.
_PROTECTED = (".env*", ".ssh", ".git/config", "*.keychain", "*.keychain-db", ".agentos-quarantine")
_RUNNER_SCRIPT = Path(__file__).resolve().parents[3] / "srt-runner" / "runner.mjs"

_DESCRIPTION = (
    "Run a shell command in an allowed folder, inside a sandbox. The user is asked before every "
    "command. It can read and write only the allowed folders and a private scratch folder, and "
    "cannot read the home folder. There is no network unless a domain is allowed. HOME and "
    "$TMPDIR point into the scratch folder; make temporary files with "
    'mktemp "$TMPDIR/name.XXXX". Give cwd as a folder inside the allowed folders.'
)


def sandbox_config(
    *,
    roots: Sequence[str],
    scratch: str,
    home: str,
    agentos_home: str,
    read_only: Sequence[str],
    allowed_domains: Sequence[str],
) -> JsonObject:
    """The srt rules for one run, from absolute paths."""
    protected = [f"{root}/**/{name}" for root in roots for name in _PROTECTED]
    protected += [agentos_home, f"{home}/.cargo/credentials*"]
    return {
        "filesystem": {
            "denyRead": [home, *protected],
            "allowRead": [*roots, scratch, *read_only],
            "allowWrite": [*roots, scratch],
            "denyWrite": [*protected, "/tmp/claude", "/private/tmp/claude"],
        },
        "network": {"allowedDomains": list(allowed_domains)},
    }


def run_env(*, path: str, scratch: str, home: str) -> dict[str, str]:
    """The only environment a command gets."""
    return {
        "PATH": path,
        "HOME": f"{scratch}/home",
        "LANG": LANG,
        "TMPDIR": f"{scratch}/tmp",
        "CARGO_HOME": f"{scratch}/cargo",
        "RUSTUP_HOME": f"{home}/.rustup",
    }


def _expand(text: str, home: str) -> str:
    return home + text[1:] if text == "~" or text.startswith("~/") else text


def _expand_path(path: str, home: str) -> str:
    return ":".join(_expand(part, home) for part in path.split(":"))


def _make_scratch() -> str:
    scratch = os.path.realpath(tempfile.mkdtemp(prefix="agentos-shell-"))  # created 0700
    for name in ("home", "tmp", "cargo"):
        os.mkdir(os.path.join(scratch, name), 0o700)
    return scratch


def _result(report: RunReport, timeout_secs: int, cap: int) -> ToolOutput:
    if report.timed_out:
        head = f"timed out after {timeout_secs} seconds and was killed"
    elif report.signal is not None:
        head = f"killed by signal {report.signal}"
    else:
        head = f"exit code {report.code}"
    blocked = [f"network access to {host} was refused" for host in report.blocked]
    sections = [
        ("stdout", report.stdout),
        ("stderr", report.stderr),
        ("sandbox blocked", "\n".join([*blocked, *report.violations])),
    ]
    body = "\n".join(f"--- {name} ---\n{text}" for name, text in sections if text)
    audit = head + ("\n" + body if body else "")
    if report.dropped:
        audit += f"\n[{report.dropped} bytes of output were not kept]"
    data = body.encode()
    if len(data) > cap:
        omitted = len(data) - cap
        body = data[:cap].decode(errors="ignore")
        body += f"\n[output truncated: {omitted} bytes omitted; the audit log has more]"
    return ToolOutput(head + ("\n" + body if body else ""), audit)


async def _refuse_domain(host: str, port: int | None) -> bool:
    return False  # asking the user comes with item 21


class ShellTool:
    """Runs a shell command in an allowed folder, inside the sandbox."""

    name = "shell"
    description = _DESCRIPTION
    source: ToolSource = BuiltIn()

    def __init__(
        self,
        folders: AllowedFolders,
        config: ShellConfig,
        runner: RunnerClient,
        *,
        home: Path,
        agentos_home: Path,
    ) -> None:
        self._folders = folders
        self._config = config
        self._runner = runner
        self._home = os.path.realpath(home)
        self._agentos_home = os.path.realpath(agentos_home)
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "The shell command to run."},
                "cwd": {
                    "type": "string",
                    "description": "The folder to run it in. Defaults to the first allowed folder.",
                },
            },
            "required": ["command"],
        }

    def _validated(self, args: JsonObject) -> tuple[str, str]:
        """The command and the absolute folder it would run in, or a `ToolError` saying why not."""
        command = args.get("command")
        if not isinstance(command, str) or not command.strip():
            raise ToolError("command must be non-empty text")
        if len(command) > MAX_COMMAND_CHARS or "\0" in command:
            raise ToolError(f"command must be at most {MAX_COMMAND_CHARS} characters, without NUL")
        try:
            command.encode()
        except UnicodeEncodeError:
            raise ToolError("command must be valid text") from None
        cwd = args.get("cwd", ".")
        if not isinstance(cwd, str):
            raise ToolError("cwd must be text")
        with self._folders.resolve(cwd) as target:
            os.close(target.open(os.O_RDONLY | os.O_DIRECTORY))  # it must be a folder
            return command, target.path

    def assess(self, args: JsonObject) -> Risk:
        """Always risky; refused outright if it could not run."""
        try:
            self._validated(args)
        except ToolError as error:
            return Refused(str(error))
        return Risky("run a shell command")

    def describe(self, args: JsonObject) -> str:
        try:
            command, cwd = self._validated(args)
        except ToolError:
            return f"run in {args.get('cwd', '.')}: {args.get('command')}"
        return f"run in {cwd}: {command}"

    async def run(self, args: JsonObject) -> ToolOutput:
        command, cwd = self._validated(args)
        scratch = _make_scratch()
        try:
            request = RunRequest(
                id=uuid.uuid7().hex,
                command=command,
                cwd=cwd,
                env=run_env(
                    path=_expand_path(self._config.path, self._home),
                    scratch=scratch,
                    home=self._home,
                ),
                config=sandbox_config(
                    roots=self._folders.paths,
                    scratch=scratch,
                    home=self._home,
                    agentos_home=self._agentos_home,
                    read_only=[_expand(p, self._home) for p in self._config.read_only],
                    allowed_domains=self._config.allowed_domains,
                ),
            )
            try:
                report = await self._runner.run(
                    request, timeout=self._config.timeout_secs, on_domain=_refuse_domain
                )
            except RunnerError as error:
                raise ToolError(f"the shell sandbox failed: {error}") from None
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        return _result(report, self._config.timeout_secs, self._config.output_cap_bytes)


async def start_shell(
    folders: AllowedFolders,
    config: ShellConfig,
    *,
    home: Path,
    agentos_home: Path,
    runner_command: Sequence[str] | None = None,
) -> ShellTool:
    """Checks that srt works here and returns the tool, or raises `RunnerError` saying why not."""
    real_home = os.path.realpath(home)
    path = _expand_path(config.path, real_home)
    if runner_command is None:
        node = shutil.which("node", path=path)
        if node is None:
            raise RunnerError("node was not found on the shell path")
        runner_command = [node, str(_RUNNER_SCRIPT)]
    runner = RunnerClient(runner_command, {"PATH": path, "HOME": real_home, "LANG": LANG})
    await runner.check()
    return ShellTool(folders, config, runner, home=home, agentos_home=agentos_home)
