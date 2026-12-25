"""The text `/status` shows."""

from __future__ import annotations

from collections.abc import Sequence

from agentos.core.escape import escape_for_display
from agentos.skills.cost import catalogue_tokens, too_many_enabled
from agentos.skills.library import FoundSkill


def shown_notes(paths: Sequence[str]) -> str:
    """The paths of the loaded project notes, escaped for display, or `none`."""
    return ", ".join(map(escape_for_display, paths)) or "none"


def shown_folders(folders: Sequence[str]) -> str:
    """The allowed folders, escaped for display, or a plain sentence when there are none."""
    return ", ".join(map(escape_for_display, folders)) or "no folder is allowed"


def shown_trusted(trusted: int) -> str:
    """How many shell commands are trusted, or `none`."""
    return f"{trusted} shell command{'s' * (trusted != 1)}" if trusted else "none"


def status_lines(
    *,
    model: str,
    mode: str,
    folders: Sequence[str],
    tools: Sequence[str],
    tasks_run: int,
    key_source: str | None,
    notes: Sequence[str] = (),
    trusted: int = 0,
    connectors: str = "connectors: none",
) -> list[str]:
    """Where things stand: model, mode, folders, tools, tasks so far and where the key came from."""
    shown_tools = ", ".join(map(escape_for_display, tools)) or "no tools"
    key = f"from the {key_source}" if key_source else "no key needed"
    return [
        f"Model:   {escape_for_display(model)}",
        f"Mode:    {escape_for_display(mode)}",
        f"Folders: {shown_folders(folders)}",
        f"Tools:   {shown_tools}",
        f"Tasks:   {tasks_run} this session",
        f"Key:     {key}",
        f"Notes:   {shown_notes(notes)}",
        f"Trusted: {shown_trusted(trusted)}",
        connectors,
    ]


def skills_hint(
    enabled: Sequence[FoundSkill], description_chars: int, warn_above: int, left_out: int = 0
) -> str | None:
    """The hint-line text: too many skills enabled and skills left out of the catalogue, or None."""
    costs = [
        catalogue_tokens(skill.checked.skill, description_chars)
        for skill in enabled
        if skill.checked is not None
    ]
    parts = [warning] if (warning := too_many_enabled(costs, warn_above)) else []
    if left_out:
        parts.append(f"{left_out} left out of the agent's catalogue")
    return "; ".join(parts) or None
