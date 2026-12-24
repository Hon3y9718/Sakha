"""What skills cost in tokens: rough estimates, always labelled so (docs/PLAN.md, CHAT 10)."""

from __future__ import annotations

from collections.abc import Sequence

from agentos.skills.skill import Skill


def estimate_tokens(text: str) -> int:
    """About how many tokens `text` is: its characters divided by four, rounded up."""
    return -(-len(text) // 4)


def catalogue_tokens(skill: Skill, description_chars: int) -> int:
    """The estimate for the skill's name and description (cut to `description_chars`)."""
    return estimate_tokens(skill.name + skill.description[:description_chars])


def loaded_tokens(skill: Skill) -> int:
    """The estimate for the skill's body, which is sent when the skill is used."""
    return estimate_tokens(skill.body)


def too_many_enabled(catalogue_costs: Sequence[int], warn_above: int) -> str | None:
    """The hint-line warning if more than `warn_above` skills are enabled, else None."""
    if len(catalogue_costs) <= warn_above:
        return None
    return (
        f"{len(catalogue_costs)} skills enabled, about {sum(catalogue_costs)} tokens on every "
        "request (estimate). /skills to trim."
    )
