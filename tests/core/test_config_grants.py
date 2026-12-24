"""Acceptance tests for the grants block in the config (docs/PLAN.md, ACC 4)."""

from agentos.core.config import parse_config


def test_acc_4_a_config_with_grants_validates_and_keeps_its_entries() -> None:
    config = parse_config(
        'model = "ollama:llama"\n\n[[grants.folder]]\npath = "/a"\nmode = "read"\n'
        'given_at = 1\nchannel = "cli"\n\n[[grants.folder]]\nnonsense = true\n'
    )
    assert len(config.grants.folder) == 2


def test_acc_4_a_config_without_grants_has_none() -> None:
    assert parse_config('model = "ollama:llama"\n').grants.folder == ()
