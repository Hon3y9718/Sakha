"""Acceptance tests for model specs (docs/PLAN.md, SPEC 1-4)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.models import (
    DEFAULT_MODEL,
    SUGGESTED_MODELS,
    ModelSpec,
    ModelSpecError,
    Provider,
)

# SPEC 1


@pytest.mark.parametrize("provider", list(Provider))
def test_spec_1_every_provider_prefix_parses(provider: Provider) -> None:
    assert ModelSpec.parse(f"{provider.value}:some-model") == ModelSpec(provider, "some-model")


def test_spec_1_the_documented_example() -> None:
    spec = ModelSpec.parse("anthropic:claude-sonnet-5-5")
    assert (spec.provider, spec.model) == (Provider.ANTHROPIC, "claude-sonnet-5-5")


# SPEC 2


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("foo:bar", "provider"),
        (":claude", "provider"),
        ("Anthropic:claude", "provider"),  # provider prefixes are exact lowercase
        ("anthropic", "':'"),
        ("anthropic:", "model"),
        ("openai:   ", "model"),
    ],
)
def test_spec_2_a_bad_spec_names_the_input_and_the_problem(text: str, problem: str) -> None:
    with pytest.raises(ModelSpecError) as caught:
        ModelSpec.parse(text)
    assert caught.value.input == text
    assert repr(text) in str(caught.value)
    assert problem in str(caught.value)


def test_spec_2_an_unknown_provider_error_lists_the_valid_providers() -> None:
    with pytest.raises(ModelSpecError) as caught:
        ModelSpec.parse("antropic:claude-sonnet-5-5")
    assert all(provider.value in str(caught.value) for provider in Provider)


# SPEC 3


@given(st.text())
def test_spec_3_any_text_gives_a_spec_or_a_spec_error(text: str) -> None:
    try:
        spec = ModelSpec.parse(text)
    except ModelSpecError:
        return
    assert str(spec) == text
    assert ModelSpec.parse(str(spec)) == spec


@given(st.sampled_from(list(Provider)), st.text())
def test_spec_3_any_model_text_after_a_valid_prefix_is_handled(
    provider: Provider, model: str
) -> None:
    text = f"{provider.value}:{model}"
    try:
        spec = ModelSpec.parse(text)
    except ModelSpecError:
        return
    assert (spec.provider, spec.model) == (provider, model)
    assert str(spec) == text


# SPEC 4


@pytest.mark.parametrize(
    ("text", "model"),
    [
        ("ollama:llama3:8b", "llama3:8b"),
        ("together:meta-llama/Llama-3-70b", "meta-llama/Llama-3-70b"),
        ("openai:GPT-4o", "GPT-4o"),
        ("openai::weird", ":weird"),
    ],
)
def test_spec_4_only_the_first_colon_separates_and_the_model_is_kept_as_written(
    text: str, model: str
) -> None:
    spec = ModelSpec.parse(text)
    assert spec.model == model
    assert str(spec) == text


@pytest.mark.parametrize(
    "model",
    [
        "claude sonnet",  # space
        "claude\n",  # newline
        "claude" + chr(0x1B) + "[31m",  # terminal escape
        "claude" + chr(0x200B) + "5",  # zero-width space
        "claude" + chr(0xA0) + "opus",  # no-break space
    ],
)
def test_spec_4_whitespace_and_non_printable_characters_in_the_model_are_rejected(
    model: str,
) -> None:
    with pytest.raises(ModelSpecError) as caught:
        ModelSpec.parse(f"anthropic:{model}")
    assert caught.value.input == f"anthropic:{model}"


# MODEL 1


def test_model_1_the_built_in_default_is_a_well_known_openai_model() -> None:
    assert ModelSpec(Provider.OPENAI, "gpt-4.1-mini") == DEFAULT_MODEL


@pytest.mark.parametrize("provider", list(Provider))
def test_model_1_every_provider_suggests_models_of_its_own_with_none_repeated(
    provider: Provider,
) -> None:
    names = SUGGESTED_MODELS[provider]
    assert names
    assert len(set(names)) == len(names)
    for name in names:
        assert ModelSpec.parse(f"{provider.value}:{name}").provider is provider


def test_model_1_the_default_is_the_first_suggestion_of_its_provider() -> None:
    assert SUGGESTED_MODELS[DEFAULT_MODEL.provider][0] == DEFAULT_MODEL.model
