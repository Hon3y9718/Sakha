"""The text `/status` shows."""

from __future__ import annotations

from collections.abc import Sequence

from agentos.core.escape import escape_for_display
from agentos.skills.cost import catalogue_tokens, too_many_enabled
from agentos.skills.library import FoundSkill


def shown_notes(paths: Sequence[str]) -> str:
    """The paths of the loaded project notes, escaped for display, or `none`."""
    return ", ".join(map(escape_for_display, paths)) or "none"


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
) -> list[str]:
    """Where things stand: model, mode, folders, tools, tasks so far and where the key came from."""
    shown_folders = ", ".join(map(escape_for_display, folders)) or "no folder is allowed"
    shown_tools = ", ".join(map(escape_for_display, tools)) or "no tools"
    shown_trusted = f"{trusted} shell command{'s' * (trusted != 1)}" if trusted else "none"
    key = f"from the {key_source}" if key_source else "no key needed"
    return [
        f"Model:   {escape_for_display(model)}",
        f"Mode:    {escape_for_display(mode)}",
        f"Folders: {shown_folders}",
        f"Tools:   {shown_tools}",
        f"Tasks:   {tasks_run} this session",
        f"Key:     {key}",
        f"Notes:   {shown_notes(notes)}",
        f"Trusted: {shown_trusted}",
    ]


def skills_hint(
    enabled: Sequence[FoundSkill], description_chars: int, warn_above: int
) -> str | None:
    """The hint-line warning when more than `warn_above` skills are enabled, else None."""
    costs = [
        catalogue_tokens(skill.checked.skill, description_chars)
        for skill in enabled
        if skill.checked is not None
    ]
    return too_many_enabled(costs, warn_above)
