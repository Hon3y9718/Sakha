"""A scripted tool for tests of the registry and the permission gate."""

from agentos.core.jsonvalue import JsonObject
from agentos.core.tools import BuiltIn, Risk, Safe, ToolSource


class FakeTool:
    """A `Tool` whose risk assessment is scripted: a `Risk`, or an exception to raise."""

    def __init__(
        self,
        name: str = "tool",
        source: ToolSource | None = None,
        assessment: Risk | Exception = Safe(),  # noqa: B008 (frozen, shared safely)
    ) -> None:
        self.name = name
        self.source = source or BuiltIn()
        self._assessment = assessment
        self.assessed_args: list[JsonObject] = []

    @property
    def assess_calls(self) -> int:
        return len(self.assessed_args)

    def assess(self, args: JsonObject) -> Risk:
        self.assessed_args.append(args)
        if isinstance(self._assessment, Exception):
            raise self._assessment
        return self._assessment
