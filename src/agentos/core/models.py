"""Model identifiers: which provider and model to talk to."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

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


@dataclass(frozen=True, slots=True)
class ToolCall:
    """The model's request to run a tool."""

    id: str
    name: str
    args: JsonObject
