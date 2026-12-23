"""Acceptance tests for skill folders in the shell sandbox (docs/PLAN.md, CHAT 22)."""

from hypothesis import given
from hypothesis import strategies as st

from agentos.core.shellrisk import Tier, classify
from agentos.tools.shell import sandbox_config

SKILL = "/agentos/skills/report"


def rules(**more: object) -> dict[str, dict[str, list[str]]]:
    config = sandbox_config(
        roots=["/work"],
        scratch="/scratch",
        home="/home/u",
        agentos_home="/agentos",
        read_only=[],
        allowed_domains=[],
        **more,  # type: ignore[arg-type]
    )
    return config  # type: ignore[return-value]


def test_chat_22_a_skill_folder_is_readable_and_never_writable() -> None:
    filesystem = rules(skill_folders=[SKILL])["filesystem"]
    assert SKILL in filesystem["allowRead"]
    assert SKILL in filesystem["denyWrite"]
    assert SKILL not in filesystem["allowWrite"]


def test_chat_22_with_no_skill_loaded_the_agentos_folder_stays_unreadable() -> None:
    filesystem = rules()["filesystem"]
    assert "/agentos" in filesystem["denyRead"]
    assert not any(path.startswith("/agentos") for path in filesystem["allowRead"])


@given(
    interpreter=st.sampled_from(["", "sh ", "bash ", "python3 ", "node ", "zsh ", "perl "]),
    name=st.from_regex(r"[a-z][a-z0-9-]{0,10}", fullmatch=True),
    ext=st.sampled_from(["sh", "py", "js", "rb"]),
    prefix=st.sampled_from(["./", "scripts/", "/agentos/skills/report/", "~/skills/"]),
)
def test_chat_22_running_a_script_is_never_tier_0(
    interpreter: str, name: str, ext: str, prefix: str
) -> None:
    assert classify(f"{interpreter}{prefix}{name}.{ext}").tier > Tier.READ_ONLY
