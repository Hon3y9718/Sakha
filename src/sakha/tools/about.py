"""The `about_sakha` tool: the agent reads what Sakha can do and how to set it up."""

from __future__ import annotations

from collections.abc import Callable

from sakha.core.jsonvalue import JsonObject
from sakha.core.tools import BuiltIn, Risk, Safe, ToolError, ToolOutput, ToolSource


class AboutTool:
    """Answers questions about Sakha itself from the catalogue; reads nothing else."""

    name = "about_sakha"
    description = (
        "Look up what Sakha can do. Call this first for any question about Sakha itself: "
        "where to open the web interface, how to let it read a folder such as Downloads, which "
        "commands exist, how to set something up. topic is commands, wizards, tools, features, "
        "setup (model, key set or not, folders, tools on) or the name of one command, wizard, "
        "tool or feature. The user types these commands and wizards, never you: tell the user "
        "the exact command to type. Read-only."
    )
    source: ToolSource = BuiltIn()

    def __init__(self, about: Callable[[str], str]) -> None:
        self._about = about
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {"topic": {"type": "string", "description": "What to look up."}},
            "required": ["topic"],
        }

    def assess(self, args: JsonObject) -> Risk:
        """Safe: it only reads the built-in catalogue."""
        return Safe()

    def describe(self, args: JsonObject) -> str:
        return f"look up {args.get('topic')} in the Sakha catalogue"

    async def run(self, args: JsonObject) -> ToolOutput:
        topic = args.get("topic")
        if not isinstance(topic, str):
            raise ToolError("topic must be text")
        text = self._about(topic)
        return ToolOutput(text, text)
