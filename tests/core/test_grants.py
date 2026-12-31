"""Acceptance tests for the rule on places that may never be granted (docs/PLAN.md, ACC 4)."""

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.grants import refusal

HOME = ("Users", "me")
AGENTOS = ("Users", "me", ".agentos")


def refused(path: str) -> bool:
    parts = tuple(part for part in path.split("/") if part)
    return refusal(parts, home=HOME, agentos_home=AGENTOS) is not None


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/Users/me",
        "/Users",  # the parent of the home folder
        "/System",
        "/System/Library/Fonts",
        "/Library",
        "/Library/Keychains",
        "/etc",
        "/private/etc/ssh",
        "/private",
        "/private/var",
        "/private/var/db",
        "/var",
        "/usr",
        "/usr/local/bin",
        "/bin",
        "/sbin",
        "/Users/me/Library",
        "/Users/me/Library/Mail",
        "/Users/me/.ssh",
        "/Users/me/.ssh/keys",
        "/Users/me/.gnupg",
        "/Users/me/.aws",
        "/Users/me/.aws/sso",
        "/Users/me/.config",  # holds gcloud
        "/Users/me/.config/gcloud",
        "/Users/me/.config/gcloud/legacy",
        "/Users/me/work/.ssh",
        "/Users/me/Desktop/old.keychain-db",
        "/Users/me/Desktop/Keychains",
        "/Users/me/.agentos",
        "/Users/me/.agentos/skills",
    ],
)
def test_acc_4_places_that_may_never_be_granted_are_refused(path: str) -> None:
    assert refused(path)


@pytest.mark.parametrize(
    "path",
    [
        "/Users/me/Desktop",
        "/Users/me/Documents/project",
        "/Users/me/.config/other",
        "/Users/me/Downloads",
        "/Volumes/Backup/photos",
        "/private/var/folders/ab/cd/T/work",
        "/tmp/work",
        "/opt/tools",
    ],
)
def test_acc_4_ordinary_folders_can_be_granted(path: str) -> None:
    assert not refused(path)


@pytest.mark.parametrize(
    "path",
    [
        "/USERS/ME",
        "/users/me/LIBRARY/Mail",
        "/Users/ME/.SSH",
        "/SYSTEM",
        "/Users/me/.AGENTOS/state",
        "/PRIVATE/ETC",
    ],
)
def test_acc_4_case_makes_no_difference(path: str) -> None:
    assert refused(path)


def test_acc_4_composed_and_decomposed_spellings_are_the_same_place() -> None:
    home = (unicodedata.normalize("NFD", "Users"), unicodedata.normalize("NFD", "m\u00e9"))
    spelled = (*home[:1], unicodedata.normalize("NFC", "m\u00e9"), "Library")
    assert refusal(spelled, home=home, agentos_home=(*home, ".agentos")) is not None


_NAME = st.text(st.characters(codec="ascii", categories=("L", "N")), min_size=1, max_size=8)


@given(below=st.lists(_NAME, max_size=3), swap=st.booleans())
def test_acc_4_everything_inside_a_protected_place_is_refused(below: list[str], swap: bool) -> None:
    for place in ("/System", "/Library", "/etc", "/usr", "/Users/me/Library", "/Users/me/.ssh"):
        shown = place.swapcase() if swap else place
        assert refused("/".join([shown, *below]))


@given(depth=st.integers(0, 2))
def test_acc_4_every_folder_above_a_protected_place_is_refused(depth: int) -> None:
    for place in ("/Users/me/.agentos/state", "/private/etc", "/Users/me/.ssh"):
        parts = place.split("/")[1:]
        assert refused("/" + "/".join(parts[: max(0, len(parts) - 1 - depth)]))


ELSEWHERE = ("srv", "agentos")  # AgentOS's own folder, away from the home folder


@pytest.mark.parametrize("from_config", [False, True])
def test_acc_4_the_folder_that_holds_the_home_folder_is_refused_even_from_the_config(
    from_config: bool,
) -> None:
    why = refusal(("users",), home=HOME, agentos_home=ELSEWHERE, from_config=from_config)
    assert why is not None


def test_acc_4_the_home_folder_itself_is_refused_unless_the_user_wrote_it_in_the_config() -> None:
    assert refusal(HOME, home=HOME, agentos_home=ELSEWHERE) is not None
    assert refusal(HOME, home=HOME, agentos_home=ELSEWHERE, from_config=True) is None
