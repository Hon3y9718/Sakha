"""What AgentOS can do, built from the real registries, for `agentos help` and `about_agentos`."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from agentos.cli.slash import COMMANDS, WIZARDS
from agentos.cli.usage import CLI_COMMANDS
from agentos.core.escape import escape_for_display
from agentos.tools.about import AboutTool
from agentos.tools.files import ListDirTool, ReadFileTool
from agentos.tools.folderaccess import RequestFolderAccessTool
from agentos.tools.search import GlobTool, SearchTool
from agentos.tools.shell import ShellTool
from agentos.tools.skilltool import ProposeSkillTool, UseSkillTool
from agentos.tools.writes import DeleteFileTool, EditFileTool, WriteFileTool

# Every built-in tool class; a test checks it against what the runtime registers.
BUILT_IN_TOOLS = (
    ListDirTool,
    ReadFileTool,
    WriteFileTool,
    EditFileTool,
    GlobTool,
    SearchTool,
    DeleteFileTool,
    RequestFolderAccessTool,
    ShellTool,
    UseSkillTool,
    ProposeSkillTool,
    AboutTool,
)
FEATURES_DIR = Path(__file__).resolve().parents[3] / "docs" / "features"
TOPICS = ("commands", "wizards", "tools", "features", "setup")


@dataclass(frozen=True, slots=True)
class Entry:
    """One thing AgentOS can do: its kind, name, one line, and what to type (empty if nothing)."""

    kind: str  # commands, wizards, tools or features
    name: str
    text: str
    command: str = ""


def _feature_entries(folder: Path) -> list[Entry]:
    entries: list[Entry] = []
    for page in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        if page.name == "README.md":
            continue
        lines = page.read_text(encoding="utf-8").splitlines()
        title = next((line[2:] for line in lines if line.startswith("# ")), page.stem)
        what = next(
            (line[len("**What:**") :] for line in lines if line.startswith("**What:**")), ""
        )
        entries.append(Entry("features", title, f"{what.strip()} (docs/features/{page.name})"))
    return entries


def entries(features_dir: Path = FEATURES_DIR) -> list[Entry]:
    """Every command, wizard, tool and feature, text escaped for display."""
    found: list[Entry] = []
    for cli in CLI_COMMANDS:
        found.append(Entry("wizards" if cli.wizard else "commands", cli.usage, cli.text, cli.usage))
    for name, text in COMMANDS:
        found.append(
            Entry("wizards" if name in WIZARDS else "commands", f"/{name}", text, f"/{name}")
        )
    found += [Entry("tools", tool.name, tool.description) for tool in BUILT_IN_TOOLS]
    found += _feature_entries(features_dir)
    return [
        Entry(
            e.kind,
            escape_for_display(e.name),
            escape_for_display(e.text),
            escape_for_display(e.command),
        )
        for e in found
    ]


def _matches(entry: Entry, topic: str) -> bool:
    name, wanted = entry.name.lower(), topic.lower()
    if entry.kind not in ("commands", "wizards"):
        return wanted == name
    words = name.split()
    short = words[1] if words[0] == "agentos" else words[0].removeprefix("/")
    if wanted.startswith("/") or wanted.startswith("agentos "):
        return wanted.removeprefix("agentos ").removeprefix("/") == short and (
            wanted.startswith("/") == name.startswith("/")
        )
    return wanted == short


def _line(entry: Entry) -> str:
    return f"{entry.name}: {entry.text}"


def about_text(topic: str, setup: str = "", features_dir: Path = FEATURES_DIR) -> str:
    """The catalogue entries for `topic` (a kind, `setup` or a name); the tool and help share it."""
    topic = topic.strip()
    if topic.lower() == "setup":
        return setup or "setup is shown in the chat: type /status."
    everything = entries(features_dir)
    chosen = [e for e in everything if e.kind == topic.lower()] or [
        e for e in everything if topic and _matches(e, topic)
    ]
    if not chosen:
        return f"No topic {escape_for_display(topic)!r}. Topics: {', '.join(TOPICS)}, or a name."
    return "\n".join(_line(e) for e in chosen)


def setup_text(
    *, model: str, key_set: bool, folders: Sequence[str], tools_on: Sequence[str]
) -> str:
    """What `/status` shows about the setup: never the key itself."""
    shown = ", ".join(map(escape_for_display, folders)) or "no folder is allowed"
    on = ", ".join(map(escape_for_display, tools_on)) or "no tools"
    key = "a key is set" if key_set else "no key is set"
    return (
        f"Model: {escape_for_display(model)}\nKey: {key}\nFolders: {shown} (allow another with "
        "`agentos folders add PATH` or /folders)\n"
        f"Tools on: {on}\n"
        "To set up AgentOS from the start, on this or a new machine: agentos setup"
    )
