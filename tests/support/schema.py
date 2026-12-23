"""Reads the argument types out of a tool's JSON Schema."""

import json

from agentos.core.tools import Tool


def argument_types(tool: Tool) -> dict[str, str]:
    """The schema's own type under the key "" and the type of each named argument."""
    schema = json.loads(json.dumps(tool.input_schema))
    return {"": schema["type"]} | {k: v["type"] for k, v in schema["properties"].items()}
