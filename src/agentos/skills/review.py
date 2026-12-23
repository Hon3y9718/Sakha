"""The text the user reads before keeping a skill, and the list of skills (CHAT 7, 8, 10)."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence

from agentos.core.escape import escape_for_display
from agentos.skills.checks import CheckedSkill
from agentos.skills.cost import catalogue_tokens, loaded_tokens
from agentos.skills.library import FoundSkill, State


def file_changes(
    old: CheckedSkill, new: CheckedSkill
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """The paths added, removed and changed from `old` to `new`, in path order."""
    before = {file.path: file.data for file in old.files}
    after = {file.path: file.data for file in new.files}
    added = tuple(path for path in after if path not in before)
    removed = tuple(path for path in before if path not in after)
    changed = tuple(path for path in after if path in before and after[path] != before[path])
    return added, removed, changed


def _estimates(checked: CheckedSkill, description_chars: int) -> str:
    return (
        f"catalogue about {catalogue_tokens(checked.skill, description_chars)} tokens, "
        f"loaded about {loaded_tokens(checked.skill)} tokens (estimate)"
    )


def review_text(
    checked: CheckedSkill,
    *,
    source: str,
    commit: str | None,
    old: CheckedSkill | None,
    description_chars: int,
) -> str:
    """Everything to read before saying yes: what it is, every file, its hash and its text.

    With `old`, the files added, removed and changed since that copy are listed too.
    """
    skill = checked.skill
    shown = escape_for_display
    lines = [
        f"Name: {shown(skill.name)}",
        f"Description: {shown(skill.description)}",
        f"Source: {shown(source)}",
    ]
    if commit is not None:
        lines.append(f"Commit: {shown(commit)}")
    tools = ", ".join(map(shown, skill.allowed_tools)) or "none listed"
    lines.append(f"Expects these tools: {tools} (this never changes what you are asked)")
    if skill.runs_commands:
        lines.append("Warning: the text has !`command` parts. AgentOS never runs them.")
    lines.append(f"Files ({len(checked.files)}):")
    lines += [
        f"  {shown(file.path)}  {len(file.data)} bytes{'  SCRIPT' if file.script else ''}"
        for file in checked.files
    ]
    if old is not None:
        for label, paths in zip(
            ("added", "removed", "changed"), file_changes(old, checked), strict=True
        ):
            lines += [f"  {shown(path)} was {label}" for path in paths]
    lines.append(f"Hash: {checked.hash}")
    lines.append(f"Tokens: {_estimates(checked, description_chars)}")
    manifest = next(file for file in checked.files if file.path == "SKILL.md")
    text = escape_for_display(manifest.data.decode(errors="replace"), keep_layout=True)
    lines += ["SKILL.md, whole:", "-----", text.rstrip("\n"), "-----"]
    return "\n".join(lines)


def list_lines(
    found: Sequence[FoundSkill],
    description_chars: int,
    builtins: Collection[str],
    loads: Mapping[str, int] | None = None,
) -> list[str]:
    """One line per skill, the most loaded first: its state and estimates, or why it is unusable."""
    counts = loads or {}
    lines: list[str] = []
    for skill in sorted(found, key=lambda skill: -counts.get(skill.name, 0)):
        line = f"{escape_for_display(skill.name)}  {skill.state.value}"
        if skill.problem is not None:
            line += f"  {escape_for_display(skill.problem)}"
        elif skill.state is State.HIDDEN:
            line += "  (a skill of this name in ~/.agentos/skills is used instead)"
        elif skill.checked is not None:
            line += f"  {_estimates(skill.checked, description_chars)}"
        if skill.name in builtins:
            line += "  (the built-in command of this name wins, so /name never runs this skill)"
        lines.append(line)
    return lines
