"""The `use_skill` tool: the agent loads a skill the user installed (docs/PLAN.md, CHAT 19)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from agentos.core.jsonvalue import JsonObject
from agentos.core.tools import BuiltIn, Risk, Safe, ToolError, ToolOutput, ToolSource
from agentos.skills.catalogue import loadable
from agentos.skills.drafts import DraftError, save_draft
from agentos.skills.library import find, skill_message
from agentos.skills.lock import LockError
from agentos.tools.files import ReadFileTool
from agentos.tools.folders import AllowedFolders

_UNAVAILABLE = "that skill is not available"


class UseSkillTool:
    """Loads an offered skill's instructions, or one supporting file from its folder."""

    name = "use_skill"
    description = (
        "Load a skill the user installed (see the list in the system prompt) and follow its "
        "instructions. With file, read one supporting file from the skill's folder instead."
    )
    source: ToolSource = BuiltIn()

    def __init__(
        self,
        home: Path,
        folders: Sequence[Path],
        only: Sequence[str],
        session: Callable[[], Sequence[str] | None],
        max_read_bytes: int,
        on_load: Callable[[Path], None] | None = None,
    ) -> None:
        self._home = home
        self._folders = folders
        self._only = only
        self._session = session
        self._max = max_read_bytes
        self._on_load = on_load
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "The skill's name."},
                "file": {
                    "type": "string",
                    "description": "A supporting file in the skill's folder, such as notes/ref.md.",
                },
            },
            "required": ["name"],
        }

    def assess(self, args: JsonObject) -> Risk:
        """Safe: it only reads skills the user installed and reviewed."""
        return Safe()

    def describe(self, args: JsonObject) -> str:
        return f"load the skill {args.get('name')}"

    async def run(self, args: JsonObject) -> ToolOutput:
        name, file = args.get("name"), args.get("file")
        if not isinstance(name, str):
            raise ToolError("name must be text")
        if file is not None and not isinstance(file, str):
            raise ToolError("file must be text")
        try:
            found = find(self._home, self._folders)
        except LockError:
            raise ToolError(_UNAVAILABLE) from None
        match = next(
            (
                (skill, checked)
                for skill, checked in loadable(found, self._only, self._session())
                if skill.name == name
            ),
            None,
        )
        if match is None:
            raise ToolError(_UNAVAILABLE)
        skill, checked = match
        if file is None:
            text = skill_message(name, checked.hash, checked.skill.body, None)
            if self._on_load is not None:
                self._on_load(skill.folder)
            return ToolOutput(text, f"loaded skill {name} (sha256 {checked.hash})")
        roots = AllowedFolders([skill.folder], skill.folder, skill.folder / ".agentos")
        try:
            return await ReadFileTool(roots, self._max).run({"path": file})
        finally:
            roots.close()


class ProposeSkillTool:
    """Saves a skill the agent drafts. The draft is inert: only the user can install it."""

    name = "propose_skill"
    description = (
        "Propose a new skill when the user asks for one or a routine keeps repeating. It is "
        "saved as a draft for the user to review; you cannot install or change skills."
    )
    source: ToolSource = BuiltIn()

    def __init__(self, home: Path) -> None:
        self._home = home
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Lowercase letters, digits and single hyphens.",
                },
                "description": {"type": "string", "description": "One line: what it does."},
                "body": {"type": "string", "description": "The instructions, as Markdown."},
            },
            "required": ["name", "description", "body"],
        }

    def assess(self, args: JsonObject) -> Risk:
        """Safe: it writes one private file outside the user's folders that nothing loads."""
        return Safe()

    def describe(self, args: JsonObject) -> str:
        return f"propose the skill {args.get('name')}"

    async def run(self, args: JsonObject) -> ToolOutput:
        name, description, body = args.get("name"), args.get("description"), args.get("body")
        if not (isinstance(name, str) and isinstance(description, str) and isinstance(body, str)):
            raise ToolError("name, description and body must be text")
        try:
            save_draft(self._home, name, description, body)
        except DraftError as error:
            raise ToolError(str(error)) from None
        return ToolOutput(
            f"Saved the draft {name}. The user can review it with /skills drafts.",
            f"drafted skill {name}",
        )
