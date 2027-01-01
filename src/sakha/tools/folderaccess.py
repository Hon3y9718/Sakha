"""The `request_folder_access` tool: the model asks for a folder; only the user's answer grants."""

from __future__ import annotations

from sakha.core.jsonvalue import JsonObject
from sakha.core.tools import BuiltIn, Risk, Safe, ToolError, ToolOutput, ToolSource
from sakha.tools.folders import REQUEST_TOOL, AllowedFolders


class RequestFolderAccessTool:
    """Names a folder the user wants used. The gate asks the user before this runs.

    The tool never grants anything: by the time it runs the user has answered, and it only reports
    whether the folder is now allowed.
    """

    name = REQUEST_TOOL
    description = (
        "Ask the user for access to a folder outside the allowed ones. You cannot grant access; "
        "the user is shown the folder and answers. Call it as soon as the user names a folder "
        'you may use (for example "You can access ~/Projects/foo"), before saying anything '
        "about access."
    )
    source: ToolSource = BuiltIn()

    def __init__(self, folders: AllowedFolders) -> None:
        self._folders = folders
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "The folder, absolute or starting with ~.",
                },
                "mode": {"type": "string", "enum": ["read", "write"], "description": "How far."},
            },
            "required": ["path", "mode"],
        }

    def assess(self, args: JsonObject) -> Risk:
        """Safe: the gate has asked the user before the call gets here."""
        return Safe()

    def describe(self, args: JsonObject) -> str:
        return f"ask for {args.get('mode')} access to {args.get('path')}"

    async def run(self, args: JsonObject) -> ToolOutput:
        path, mode = args.get("path"), args.get("mode")
        if not isinstance(path, str) or mode not in ("read", "write"):
            raise ToolError("path must be text and mode must be read or write")
        folder = self._folders.requested(path)
        if not self._folders.allows(folder, write=mode == "write"):
            raise ToolError(f"{mode} access to {folder} was not given")
        text = f"{folder} is allowed for {'reading and writing' if mode == 'write' else 'reading'}"
        return ToolOutput(text, text)
