"""The shell tool: runs one command at a time inside the srt sandbox, after the user approves."""

from __future__ import annotations

import ipaddress
import os
import shutil
import socket
import stat
import tempfile
import uuid
from collections import deque
from collections.abc import Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from sakha.core.config import ShellConfig
from sakha.core.jsonvalue import JsonObject
from sakha.core.shellrisk import Risk as CommandRisk
from sakha.core.shellrisk import Tier, classify, is_trusted
from sakha.core.tools import (
    BuiltIn,
    NetworkAsker,
    Refused,
    Risk,
    Risky,
    Safe,
    ToolError,
    ToolOutput,
    ToolSource,
    network_asker,
)
from sakha.tools.folders import (
    CREDENTIAL_FILES,
    HOME_REFUSED,
    HOME_REFUSED_SUFFIX,
    HOME_WRITE_REFUSED,
    OLD_QUARANTINE_NAME,
    SRT_PROTECTED,
    AllowedFolders,
)
from sakha.tools.runner import RunnerClient, RunnerError, RunReport, RunRequest

MAX_COMMAND_CHARS = 20000
MAX_DOMAIN_QUESTIONS = 5  # different addresses one command may put to the user
OWN_NETWORK_NOTE = "this is an address on your own machine or network"
LANG = "en_US.UTF-8"
# Names the file tools never touch (docs/PLAN.md, FILE 3 and 10), as srt path patterns.
_PROTECTED = (
    ".env*",
    ".ssh",
    ".git/config",
    "*.keychain",
    "*.keychain-db",
    ".sakha-quarantine",
    OLD_QUARANTINE_NAME,
)
# The folders of the skills the running task has loaded; the agent's runtime sets a set per task.
loaded_skill_folders: ContextVar[set[Path] | None] = ContextVar(
    "loaded_skill_folders", default=None
)
_PACKAGE = Path(__file__).resolve().parents[1]


def find_runner_script(package: Path) -> Path:
    """The checkout's runner beside `src/` when there is one, else the copy inside the package."""
    packaged = package / "srt-runner" / "runner.mjs"
    checkout = package.parents[1] / "srt-runner" / "runner.mjs"
    return checkout if checkout.is_file() else packaged


RUNNER_SCRIPT = find_runner_script(_PACKAGE)

_DESCRIPTION = (
    "Run a shell command in an allowed folder, inside a sandbox. The user is asked before any "
    "command that is not read-only or trusted. It can read and write only the allowed folders "
    "and a private scratch folder, and cannot read the home folder. There is no network unless "
    "a domain is allowed. HOME and "
    "$TMPDIR point into the scratch folder; make temporary files with "
    'mktemp "$TMPDIR/name.XXXX". Give cwd as a folder inside the allowed folders.'
)


def sandbox_config(
    *,
    roots: Sequence[str],
    scratch: str,
    home: str,
    sakha_home: str,
    read_only: Sequence[str],
    allowed_domains: Sequence[str],
    skill_folders: Sequence[str] = (),
    write_roots: Sequence[str] | None = None,
    wide_home: str | None = None,
) -> JsonObject:
    """The srt rules for one run, from absolute paths.

    Every root can be read; only `write_roots` (all of them if not given) can be written.
    `skill_folders` can be read, so their scripts run, but are never writable. When `wide_home`
    (a root) is the whole home folder, the places that stay refused in it are denied for both,
    and the home is allowed for reading around them, since srt lets an allow beat a deny.
    """
    protected = [f"{root}/**/{name}" for root in roots for name in _PROTECTED]
    protected += [sakha_home, f"{home}/.cargo/credentials*"]
    protected += [f"/**/{name}" for name in CREDENTIAL_FILES]  # anywhere, so one entry each
    # srt anchors its own list at the runner's folder, so repeat it for each allowed folder
    plantable = [
        f"{root}/**/{name}{tail}"
        for root in roots
        for name in (*SRT_PROTECTED, ".git/hooks")
        for tail in ("", "/**")
    ]
    plantable += [f"{root}/**/.git" for root in roots]
    existing = _existing_protected(roots)
    protected += existing
    plantable += existing
    readable = list(roots)
    write_refused: list[str] = []
    if wide_home is not None:
        refused = [f"{wide_home}/{'/'.join(place)}" for place in HOME_REFUSED]
        refused.append(f"{wide_home}/*{HOME_REFUSED_SUFFIX}")
        protected += [*refused, *(f"{wide_home}/{name}" for name in _PROTECTED)]
        write_refused = [f"{wide_home}/{'/'.join(place)}" for place in HOME_WRITE_REFUSED]
        readable = [
            path
            for root in roots
            for path in (
                _readable_around(root, [*refused, sakha_home]) if root == wide_home else [root]
            )
        ]
    return {
        "filesystem": {
            "denyRead": [home, *protected],
            "allowRead": [*readable, scratch, *read_only, *skill_folders],
            "allowWrite": [*(roots if write_roots is None else write_roots), scratch],
            "denyWrite": [
                *protected,
                *plantable,
                *write_refused,
                *skill_folders,
                "/tmp/claude",
                "/private/tmp/claude",
            ],
        },
        "network": {"allowedDomains": list(allowed_domains)},
    }


_WALK_DEPTH = 8
_WALK_ENTRIES = 20000
_WALK_SKIP = (".git", "node_modules", ".venv")
_PROTECTED_NAMES = (*_PROTECTED, *SRT_PROTECTED, ".git/hooks", *CREDENTIAL_FILES)
_PATTERN_CHARS = "*?[]{}"  # a name with these would act as a pattern in the sandbox rules


def _is_refused(path: str, place: str) -> bool:
    """Whether the path is the refused place (a place with a `*` is a pattern)."""
    if "*" in place:
        return fnmatchcase(path.casefold(), place.casefold())
    return path.casefold() == place.casefold()


def _readable_around(folder: str, refused: Sequence[str]) -> list[str]:
    """The folder, or what is in it, left out wherever a refused place is (and not a link)."""
    below = [place for place in refused if place.casefold().startswith(folder.casefold() + "/")]
    if not below:
        return [folder]
    paths: list[str] = []
    try:
        entries = sorted(os.scandir(folder), key=lambda entry: entry.name)
    except OSError:
        return []
    for entry in entries:
        if (
            not any(_is_refused(entry.path, place) for place in refused)
            and not entry.is_symlink()
            and not any(char in entry.name for char in _PATTERN_CHARS)
        ):
            paths += _readable_around(entry.path, below)
    return paths


def run_env(*, path: str, scratch: str, home: str) -> dict[str, str]:
    """The only environment a command gets."""
    return {
        "PATH": path,
        "HOME": f"{scratch}/home",
        "LANG": LANG,
        "TMPDIR": f"{scratch}/tmp",
        "CARGO_HOME": f"{scratch}/cargo",
        "RUSTUP_HOME": f"{home}/.rustup",
        # system config off, and the repository settings that start programs emptied
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "core.fsmonitor",
        "GIT_CONFIG_VALUE_0": "",
        "GIT_CONFIG_KEY_1": "diff.external",
        "GIT_CONFIG_VALUE_1": "",
    }


def _expand(text: str, home: str) -> str:
    return home + text[1:] if text == "~" or text.startswith("~/") else text


def _expand_path(path: str, home: str) -> str:
    return ":".join(_expand(part, home) for part in path.split(":"))


def _odd_dot_git(cwd: str, roots: Sequence[str]) -> bool:
    """True if the nearest `.git` from cwd up to its allowed folder is a file or a link."""
    here = Path(cwd)
    for root in map(Path, roots):
        if root == here or root in here.parents:
            for folder in (here, *here.parents):
                try:
                    return not stat.S_ISDIR(os.lstat(folder / ".git").st_mode)
                except OSError:
                    if folder == root:
                        return False
    return False


def _make_scratch() -> str:
    scratch = os.path.realpath(tempfile.mkdtemp(prefix="sakha-shell-"))  # created 0700
    for name in ("home", "tmp", "cargo"):
        os.mkdir(os.path.join(scratch, name), 0o700)
    return scratch


def _tier_number(risk: CommandRisk) -> str:
    return "unclear" if risk.tier is Tier.UNCLEAR else str(int(risk.tier))


def _tier_text(risk: CommandRisk) -> str:
    number = _tier_number(risk)
    return number if risk.tier is Tier.UNCLEAR else f"tier {number}"


def _result(
    report: RunReport,
    timeout_secs: int,
    cap: int,
    *,
    fields: tuple[tuple[str, str], ...],
    not_all_asked: bool = False,
) -> ToolOutput:
    if report.timed_out:
        head = f"timed out after {timeout_secs} seconds and was killed"
    elif report.signal is not None:
        head = f"killed by signal {report.signal}"
    else:
        head = f"exit code {report.code}"
    blocked = [f"network access to {host} was refused" for host in dict.fromkeys(report.blocked)]
    if not_all_asked:
        blocked.append(
            f"only the first {MAX_DOMAIN_QUESTIONS} addresses were asked about; "
            "the rest were refused"
        )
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
    return ToolOutput(head + ("\n" + body if body else ""), audit, audit_fields=fields)


def address_note(host: str) -> str:
    """A warning for an address on the user's own machine or network, else nothing."""
    name = host.strip("[]").rstrip(".").lower()
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        try:  # shorthand like 127.1 or 2130706433, which the system also reads as an address
            address = ipaddress.ip_address(socket.inet_ntoa(socket.inet_aton(name)))
        except OSError, ValueError:
            return OWN_NETWORK_NOTE if name == "localhost" or name.endswith(".localhost") else ""
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return "" if address.is_global else OWN_NETWORK_NOTE


@dataclass(slots=True)
class _Questions:
    """Puts a command's blocked addresses to the user: each once, and only a few of them."""

    asker: NetworkAsker | None
    timeout_secs: float
    answers: dict[tuple[str, int | None], bool] = field(
        default_factory=dict[tuple[str, int | None], bool]
    )
    not_all_asked: bool = False

    async def __call__(self, host: str, port: int | None) -> bool:
        if self.asker is None:
            return False
        known = self.answers.get((host.lower(), port))
        if known is not None:
            return known
        if len(self.answers) >= MAX_DOMAIN_QUESTIONS:
            self.not_all_asked = True
            return False
        allowed = await self.asker.allow_network(host, port, address_note(host), self.timeout_secs)
        self.answers[(host.lower(), port)] = allowed
        return allowed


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
        trusted: tuple[tuple[str, ...], ...] = (),
        home: Path,
        sakha_home: Path,
    ) -> None:
        self._trusted = trusted
        self._folders = folders
        self._config = config
        self._runner = runner
        self._home = os.path.realpath(home)
        self._sakha_home = os.path.realpath(sakha_home)
        self._allowed_domains = list(config.allowed_domains)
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

    @property
    def runner(self) -> RunnerClient:
        """The sandbox runner, for other fetches that must run inside the same sandbox."""
        return self._runner

    @property
    def path(self) -> str:
        """The PATH the shell's commands find programs on."""
        return _expand_path(self._config.path, self._home)

    def allow_domain(self, pattern: str) -> None:
        """Lets later commands reach this address, as if it had been in the config all along."""
        if pattern not in self._allowed_domains:
            self._allowed_domains.append(pattern)

    def trust(self, rule: tuple[str, ...]) -> None:
        """Lets later commands that match this rule run without asking, as if it had been saved."""
        if rule not in self._trusted:
            self._trusted = (*self._trusted, rule)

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
            if (
                not self._folders.writable(target.path)
                and classify(command).tier is not Tier.READ_ONLY
            ):
                raise ToolError(
                    "that folder was only granted for reading: only read-only commands run there"
                )
            return command, target.path

    def assess(self, args: JsonObject) -> Risk:
        """Safe if read-only or trusted, refused if forbidden or it could not run, else risky."""
        try:
            command, cwd = self._validated(args)
        except ToolError as error:
            return Refused(str(error))
        risk = classify(command)
        if risk.tier is Tier.FORBIDDEN:
            return Refused(f"{_tier_text(risk)}: {risk.reason}")
        if risk.tier is Tier.READ_ONLY:
            if any(words[0] == "git" for words in risk.commands) and _odd_dot_git(
                cwd, self._folders.paths
            ):
                return Risky("tier 1: .git here is a file or a link, not a real repository folder")
            return Safe()
        if is_trusted(command, self._trusted):
            return Safe()
        return Risky(f"{_tier_text(risk)}: {risk.reason}")

    def describe(self, args: JsonObject) -> str:
        try:
            command, cwd = self._validated(args)
        except ToolError:
            return f"run in {args.get('cwd', '.')}: {args.get('command')}"
        return f"run in {cwd}: {command}"

    async def run(self, args: JsonObject) -> ToolOutput:
        command, cwd = self._validated(args)
        fields = (("tier", _tier_number(classify(command))),)
        if is_trusted(command, self._trusted):
            fields += (("rule", "trusted"),)
        scratch = _make_scratch()
        try:
            request = RunRequest(
                id=uuid.uuid7().hex,
                command=command,
                cwd=cwd,
                env={
                    **run_env(
                        path=_expand_path(self._config.path, self._home),
                        scratch=scratch,
                        home=self._home,
                    ),
                    # git never looks for a repository above an allowed folder
                    "GIT_CEILING_DIRECTORIES": ":".join(
                        dict.fromkeys(str(Path(root).parent) for root in self._folders.paths)
                    ),
                },
                config=sandbox_config(
                    roots=self._folders.paths,
                    write_roots=self._folders.write_paths,
                    wide_home=self._folders.wide_home,
                    scratch=scratch,
                    home=self._home,
                    sakha_home=self._sakha_home,
                    read_only=[_expand(p, self._home) for p in self._config.read_only],
                    allowed_domains=tuple(self._allowed_domains),
                    skill_folders=sorted(
                        os.path.realpath(p) for p in loaded_skill_folders.get() or ()
                    ),
                ),
            )
            questions = _Questions(network_asker.get(), self._config.domain_approval_timeout_secs)
            try:
                report = await self._runner.run(
                    request, timeout=self._config.timeout_secs, on_domain=questions
                )
            except RunnerError as error:
                raise ToolError(f"the shell sandbox failed: {error}") from None
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        return _result(
            report,
            self._config.timeout_secs,
            self._config.output_cap_bytes,
            fields=fields,
            not_all_asked=questions.not_all_asked,
        )


async def start_shell(
    folders: AllowedFolders,
    config: ShellConfig,
    *,
    home: Path,
    sakha_home: Path,
    runner_command: Sequence[str] | None = None,
) -> ShellTool:
    """Checks that srt works here and returns the tool, or raises `RunnerError` saying why not."""
    real_home = os.path.realpath(home)
    path = _expand_path(config.path, real_home)
    if runner_command is None:
        node = shutil.which("node", path=path)
        if node is None:
            raise RunnerError("node was not found on the shell path")
        runner_command = [node, str(RUNNER_SCRIPT)]
    env = {"PATH": path, "HOME": real_home, "LANG": LANG}
    if os.environ.get("SAKHA_IN_CONTAINER") == "1":  # the one fixed flag the runner may see
        env["SAKHA_IN_CONTAINER"] = "1"
    runner = RunnerClient(runner_command, env)
    await runner.check()
    trusted = tuple(tuple(rule.split()) for rule in config.trusted)
    return ShellTool(folders, config, runner, trusted=trusted, home=home, sakha_home=sakha_home)


def _is_protected_name(path: str) -> bool:
    parts = path.split("/")
    return any(
        fnmatchcase("/".join(parts[-(pattern.count("/") + 1) :]), pattern)
        for pattern in _PROTECTED_NAMES
    )


def _existing_protected(roots: Sequence[str]) -> list[str]:
    """Concrete paths of protected files and folders that exist now, as srt on Linux ignores globs.

    Bounded walk that never follows links; a credential file created during the run is not covered.
    """
    found: set[str] = set()
    seen = 0
    for root in roots:
        pending = deque([(root, 0)])
        while pending:
            folder, depth = pending.popleft()
            try:
                entries = sorted(os.scandir(folder), key=lambda entry: entry.name)
            except OSError:
                continue
            for entry in entries:
                seen += 1
                if seen > _WALK_ENTRIES:
                    return sorted(found)
                if _is_protected_name(entry.path):
                    if not any(char in entry.path for char in _PATTERN_CHARS):
                        found.add(entry.path)
                    continue
                if entry.name == ".git":
                    found.update(
                        path
                        for path in (f"{entry.path}/hooks", f"{entry.path}/config")
                        if os.path.lexists(path)
                    )
                elif (
                    depth + 1 < _WALK_DEPTH
                    and entry.name not in _WALK_SKIP
                    and entry.is_dir(follow_symlinks=False)
                ):
                    pending.append((entry.path, depth + 1))
    return sorted(found)
