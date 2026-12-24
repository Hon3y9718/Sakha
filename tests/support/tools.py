"""A scripted tool for tests of the registry, the permission gate and the agent loop."""

from agentos.core.jsonvalue import JsonObject
from agentos.core.tools import BuiltIn, Risk, Safe, ToolOutput, ToolSource, network_asker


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


class AskingTool(FakeTool):
    """A tool that asks the user to let it reach an address while it runs, as the shell does."""

    def __init__(
        self,
        name: str = "net",
        host: str = "example.com",
        port: int | None = 443,
        note: str = "",
        timeout_secs: float = 5.0,
    ) -> None:
        super().__init__(name)
        self.host, self.port, self.note, self.timeout_secs = host, port, note, timeout_secs
        self.finished = False

    async def run(self, args: JsonObject) -> ToolOutput:
        asker = network_asker.get()
        allowed = (
            False
            if asker is None
            else await asker.allow_network(self.host, self.port, self.note, self.timeout_secs)
        )
        self.finished = True
        return ToolOutput(f"allowed={allowed}", f"allowed={allowed}")


class ProbeTool(FakeTool):
    """A tool that notes which asker it was given on each run."""

    def __init__(self, name: str = "probe") -> None:
        super().__init__(name)
        self.askers: list[object] = []

    async def run(self, args: JsonObject) -> ToolOutput:
        self.askers.append(network_asker.get())
        return ToolOutput("ok", "ok")
