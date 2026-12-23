"""Acceptance tests for naming where a provider's requests go (docs/PLAN.md, MODEL 10)."""

import pytest
from agentos.models.hosts import provider_host

from agentos.core.models import Provider

KNOWN = {
    Provider.OPENAI: "api.openai.com",
    Provider.ANTHROPIC: "api.anthropic.com",
    Provider.GEMINI: "generativelanguage.googleapis.com",
    Provider.TOGETHER: "api.together.xyz",
    Provider.OLLAMA: "localhost",
}


@pytest.mark.parametrize(("provider", "host"), KNOWN.items())
def test_model_10_the_host_is_the_one_the_adapter_sends_to(provider: Provider, host: str) -> None:
    assert provider_host(provider) == host


@pytest.mark.parametrize("provider", list(Provider))
def test_model_10_every_provider_has_a_plain_host_name(provider: Provider) -> None:
    host = provider_host(provider)
    assert host
    assert host.isascii()
    assert "/" not in host
    assert ":" not in host
