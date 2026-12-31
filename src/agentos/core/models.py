"""Model identifiers: which provider and model to talk to."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Literal, Protocol

from agentos.core.jsonvalue import JsonObject


class Provider(Enum):
    """A model provider. The value is the prefix used in config strings."""

    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    OPENAI = "openai"
    TOGETHER = "together"
    GROQ = "groq"
    DEEPSEEK = "deepseek"
    QWEN = "qwen"
    DEEPINFRA = "deepinfra"
    OLLAMA = "ollama"


class ModelSpecError(ValueError):
    """A string that is not a valid `provider:model` spec."""

    def __init__(self, text: str, problem: str) -> None:
        super().__init__(f"invalid model {text!r}: {problem}")
        self.input = text


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """A provider and one of its models, written `provider:model` in config."""

    provider: Provider
    model: str

    def __post_init__(self) -> None:
        text = f"{self.provider.value}:{self.model}"
        if not self.model.strip():
            raise ModelSpecError(text, "the model name is empty")
        if any(c.isspace() or not c.isprintable() for c in self.model):
            raise ModelSpecError(text, "the model name has whitespace or non-printable characters")

    @classmethod
    def parse(cls, text: str) -> ModelSpec:
        """Parses `provider:model`; raises `ModelSpecError` for anything else.

        Only the first colon separates the two parts, so `ollama:llama3:8b` is model `llama3:8b`.
        """
        prefix, colon, model = text.partition(":")
        if not colon:
            raise ModelSpecError(text, "missing ':' between provider and model")
        try:
            provider = Provider(prefix)
        except ValueError:
            known = ", ".join(p.value for p in Provider)
            raise ModelSpecError(text, f"unknown provider {prefix!r} (known: {known})") from None
        return cls(provider, model)

    def __str__(self) -> str:
        return f"{self.provider.value}:{self.model}"


DEFAULT_MODEL = ModelSpec(Provider.OPENAI, "gpt-4.1-mini")

# The first name is the one used when a provider is chosen; the rest are stronger or alternatives.
SUGGESTED_MODELS: Mapping[Provider, tuple[str, ...]] = {
    Provider.OPENAI: ("gpt-4.1-mini", "gpt-4.1", "gpt-4o"),
    Provider.ANTHROPIC: ("claude-sonnet-5-5", "claude-opus-5-5"),
    Provider.GEMINI: ("gemini-2.5-flash", "gemini-2.5-pro"),
    Provider.TOGETHER: ("deepseek-ai/DeepSeek-V4.1-Flash", "moonshotai/Kimi-K3.1-Pro"),
    Provider.GROQ: ("llama-3.3-70b-versatile",),
    Provider.DEEPSEEK: ("deepseek-chat", "deepseek-reasoner"),
    Provider.QWEN: ("qwen-plus", "qwen-max"),
    Provider.DEEPINFRA: ("meta-llama/Llama-3.3-70B-Instruct",),
    Provider.OLLAMA: ("llama3.1:8b",),
}


@dataclass(frozen=True, slots=True)
class ProviderPage:
    """How a provider is named to the user and where they get a key; text only, never fetched."""

    display_name: str
    key_page: str


PROVIDER_PAGES: Mapping[Provider, ProviderPage] = {
    Provider.OPENAI: ProviderPage("OpenAI", "https://platform.openai.com/api-keys"),
    Provider.ANTHROPIC: ProviderPage("Anthropic", "https://console.anthropic.com/settings/keys"),
    Provider.GEMINI: ProviderPage("Google Gemini", "https://aistudio.google.com/apikey"),
    Provider.TOGETHER: ProviderPage("Together AI", "https://api.together.ai/settings/api-keys"),
    Provider.GROQ: ProviderPage("Groq", "https://console.groq.com/keys"),
    Provider.DEEPSEEK: ProviderPage("DeepSeek", "https://platform.deepseek.com/api_keys"),
    Provider.QWEN: ProviderPage("Qwen (Alibaba Cloud)", "https://bailian.console.aliyun.com/"),
    Provider.DEEPINFRA: ProviderPage("DeepInfra", "https://deepinfra.com/dash/api_keys"),
}


@dataclass(frozen=True, slots=True)
class ToolCall:
    """The model's request to run a tool."""

    id: str
    name: str
    args: JsonObject
    bad_arguments: bool = (
        False  # the model sent arguments that were not valid JSON; `args` is empty
    )
    signature: str | None = None  # opaque provider data, sent back unchanged and never shown


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """How a tool is described to the model."""

    name: str
    description: str
    input_schema: JsonObject


@dataclass(frozen=True, slots=True)
class TextPart:
    """Text from the model."""

    text: str


type Part = TextPart | ToolCall


@dataclass(frozen=True, slots=True)
class ToolResult:
    """What a tool call returned, sent back to the model."""

    call_id: str
    content: str
    is_error: bool


@dataclass(frozen=True, slots=True)
class UserMessage:
    """A message from the user."""

    text: str


@dataclass(frozen=True, slots=True)
class AssistantMessage:
    """A reply from the model: text and tool calls."""

    parts: tuple[Part, ...]


@dataclass(frozen=True, slots=True)
class ToolResultsMessage:
    """The results of the tool calls in the previous assistant message."""

    results: tuple[ToolResult, ...]


type Message = UserMessage | AssistantMessage | ToolResultsMessage


@dataclass(frozen=True, slots=True)
class ModelRequest:
    """Everything sent to the model for one turn."""

    system: str
    messages: tuple[Message, ...]
    tools: tuple[ToolSpec, ...]


@dataclass(frozen=True, slots=True)
class Usage:
    """Tokens used by one model call."""

    input_tokens: int
    output_tokens: int


DEFAULT_MAX_OUTPUT_TOKENS = 4096
MAX_OUTPUT_TOKENS_LIMIT = 32768


@dataclass(frozen=True, slots=True)
class ModelResponse:
    """The model's reply and what it cost in tokens."""

    parts: tuple[Part, ...]
    usage: Usage
    cut_off_at: int | None = None  # set to the token limit when the reply stopped at it


type ModelErrorKind = Literal["auth", "rate_limited", "http", "malformed", "transport"]


class ModelError(Exception):
    """A model call failed. `kind` says how; the message may hold provider text."""

    def __init__(self, kind: ModelErrorKind, message: str = "") -> None:
        super().__init__(message or kind)
        self.kind = kind


type TextSink = Callable[[str], None]


class ModelProvider(Protocol):
    """A model the agent can talk to."""

    @property
    def spec(self) -> ModelSpec:
        """Which provider and model this is."""
        ...

    async def complete(
        self, request: ModelRequest, on_text: TextSink | None = None
    ) -> ModelResponse:
        """One turn. Raises `ModelError` if the call fails.

        With `on_text` the reply is streamed: each piece of reply text is handed over, in order,
        as it arrives. The response returned at the end is the same either way.
        """
        ...
