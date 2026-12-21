"""A scripted tool for tests of the registry, the permission gate and the agent loop."""

from agentos.core.jsonvalue import JsonObject
from agentos.core.tools import BuiltIn, Risk, Safe, ToolOutput, ToolSource


class FakeTool:
    """A `Tool` whose answers are scripted.

    `assessment` is a `Risk` or an exception to raise from `assess`; `output` is a `ToolOutput`
    or an exception to raise from `run` (even `asyncio.CancelledError`). Every call is recorded.
    """

    def __init__(
        self,
        name: str = "tool",
        source: ToolSource | None = None,
        assessment: Risk | Exception = Safe(),  # noqa: B008 (frozen, shared safely)
        output: ToolOutput | BaseException = ToolOutput("ok", "ok"),  # noqa: B008
        order: list[str] | None = None,
    ) -> None:
        self.name = name
        self.description = f"the {name} tool"
        self.input_schema: JsonObject = {"type": "object"}
        self.source = source or BuiltIn()
        self._assessment = assessment
        self._output = output
        self._order = order
        self.assessed_args: list[JsonObject] = []
        self.ran_with: list[JsonObject] = []

    @property
    def assess_calls(self) -> int:
        return len(self.assessed_args)

    def assess(self, args: JsonObject) -> Risk:
        self.assessed_args.append(args)
        if isinstance(self._assessment, Exception):
            raise self._assessment
        return self._assessment

    def describe(self, args: JsonObject) -> str:
        return f"run {self.name} with {args}"

    async def run(self, args: JsonObject) -> ToolOutput:
        self.ran_with.append(args)
        if self._order is not None:
            self._order.append(self.name)
        if isinstance(self._output, BaseException):
            raise self._output
        return self._output
