"""Acceptance tests for the skill address parser (docs/PLAN.md, CHAT 12 and 13 hosts)."""

import re
from typing import Literal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.skills.sources import (
    CloneSource,
    GitSource,
    SourceError,
    WebSource,
    hosts_to_contact,
    parse_clone_source,
    parse_source,
)

ACCEPTED = [
    ("https://github.com/acme/skills", GitSource("github.com", "acme", "skills", None, None)),
    (
        "https://github.com/acme/skills/tree/v1.2",
        GitSource("github.com", "acme", "skills", "v1.2", None),
    ),
    (
        "https://github.com/acme/skills/tree/main/tools/report",
        GitSource("github.com", "acme", "skills", "main", "tools/report"),
    ),
    ("https://gitlab.com/acme/skills", GitSource("gitlab.com", "acme", "skills", None, None)),
    (
        "https://gitlab.com/acme/skills/-/tree/dev/tools/report",
        GitSource("gitlab.com", "acme", "skills", "dev", "tools/report"),
    ),
    (
        "https://example.org/files/report.zip",
        WebSource("https://example.org/files/report.zip", "example.org", "zip"),
    ),
    (
        "https://Example.org:443/files/report.tar.gz",
        WebSource("https://example.org/files/report.tar.gz", "example.org", "tar.gz"),
    ),
    (
        "https://example.org/report/SKILL.md",
        WebSource("https://example.org/report/SKILL.md", "example.org", "skill_md"),
    ),
    ("https://gitlab.com/acme/skills/", GitSource("gitlab.com", "acme", "skills", None, None)),
    (  # an archive on a git host's own site is still a plain web address
        "https://github.com/acme/skills/archive/main.zip",
        WebSource("https://github.com/acme/skills/archive/main.zip", "github.com", "zip"),
    ),
]

REFUSED = [
    ("http://github.com/acme/skills", "https"),
    ("git@github.com:acme/skills.git", "https"),
    ("ssh://git@github.com/acme/skills", "https"),
    ("ftp://example.org/a.zip", "https"),
    ("https://user@example.org/a.zip", "user"),
    ("https://user:pw@example.org/a.zip", "user"),
    ("https://example.org:8443/a.zip", "port"),
    ("https://example.org:abc/a.zip", "port"),
    ("https://example.org/page.html", "ending"),
    ("https://example.org/a.zip?token=1", "query"),
    ("https://example.org/a.zip#x", "query"),
    ("https://github.com/acme", "ending"),
    ("https://github.com/acme/skills/tree", "ending"),
    ("https://github.com/acme/skills/tree/main/../x", "unsafe"),
    ("https://gitlab.com/acme/skills/tree/main", "ending"),
    ("https:///a.zip", "host"),
    ("https://exa mple.org/a.zip", "characters"),
    ("https://example.org/a‮.zip", "characters"),
    ("https://example.org/a\n.zip", "characters"),
    ("https://github.com/acme/skills/tree/ma%69n", "unsafe"),
    ("https://example.org/.zip", "ending"),
    ("https://example.org/.tar.gz", "ending"),
    ("", "https"),
    ("   ", "https"),
    ("https://example.org/" + "a/" * 2000 + "x.zip", "long"),
]


@pytest.mark.parametrize(("address", "expected"), ACCEPTED)
def test_chat_12_accepted_addresses(address: str, expected: GitSource | WebSource) -> None:
    assert parse_source(address) == expected


@pytest.mark.parametrize(("address", "reason"), REFUSED)
def test_chat_12_refused_addresses_say_why(address: str, reason: str) -> None:
    with pytest.raises(SourceError, match=reason):
        parse_source(address)


def test_chat_12_the_longest_allowed_address_is_accepted() -> None:
    address = "https://example.org/" + "a" * (2048 - len("https://example.org/") - 4) + ".zip"
    assert len(address) == 2048
    assert isinstance(parse_source(address), WebSource)


def test_chat_12_surrounding_spaces_are_ignored() -> None:
    assert parse_source("  https://gitlab.com/acme/skills\n") == parse_source(
        "https://gitlab.com/acme/skills"
    )


def test_chat_13_hosts_named_before_connecting() -> None:
    assert hosts_to_contact(parse_source("https://github.com/a/b")) == (
        "api.github.com",
        "codeload.github.com",
    )
    assert hosts_to_contact(parse_source("https://gitlab.com/a/b")) == ("gitlab.com",)
    assert hosts_to_contact(parse_source("https://example.org/x.zip")) == ("example.org",)


_NAME = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9_-]{0,15}", fullmatch=True)


@given(st.text(max_size=300))
def test_chat_12_any_text_is_accepted_safely_or_refused(text: str) -> None:
    try:
        source = parse_source(text)
    except SourceError:
        return
    hosts = hosts_to_contact(source)
    assert hosts
    if isinstance(source, WebSource):
        assert re.fullmatch(r"https://[a-z0-9.-]+/[^\s?#]*", source.url)
        assert source.url.endswith((".zip", ".tar.gz", "SKILL.md"))
        assert hosts == (source.host,)


@given(st.text(max_size=200))
def test_chat_12_nothing_but_https_is_accepted(text: str) -> None:
    if not text.strip().lower().startswith("https://"):
        with pytest.raises(SourceError):
            parse_source(text)


@given(
    _NAME, _NAME, _NAME, st.lists(_NAME, max_size=3), st.sampled_from(["github.com", "gitlab.com"])
)
def test_chat_12_git_addresses_round_trip(
    owner: str, repo: str, ref: str, folders: list[str], host: Literal["github.com", "gitlab.com"]
) -> None:
    joined = "/".join(folders) or None
    middle = "tree" if host == "github.com" else "-/tree"
    tail = f"/{middle}/{ref}" + (f"/{joined}" if joined else "")
    assert parse_source(f"https://{host}/{owner}/{repo}{tail}") == GitSource(
        host, owner, repo, ref, joined
    )


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        (
            "https://git.example.org/acme/skills.git",
            CloneSource("git.example.org", "https://git.example.org/acme/skills.git", None),
        ),
        (
            "https://Git.example.org:443/a/b/skills.git#v1.2",
            CloneSource("git.example.org", "https://git.example.org/a/b/skills.git", "v1.2"),
        ),
        (
            "https://git.example.org/skills.git#release/2",
            CloneSource("git.example.org", "https://git.example.org/skills.git", "release/2"),
        ),
        (
            "https://git.example.org/skills.git#" + "x" * 200,
            CloneSource("git.example.org", "https://git.example.org/skills.git", "x" * 200),
        ),
    ],
)
def test_chat_23_clone_addresses_are_accepted(address: str, expected: CloneSource) -> None:
    assert parse_clone_source(address) == expected


@pytest.mark.parametrize(
    "address",
    [
        "http://git.example.org/a.git",
        "git@git.example.org:a/b.git",
        "ssh://git.example.org/a.git",
        "https://user@git.example.org/a.git",
        "https://git.example.org:8443/a.git",
        "https://git.example.org/a",
        "https://git.example.org/.git",
        "https://git.example.org/a/../b.git",
        "https://git.example.org/./b.git",
        "https://git.example.org/a.git?x=1",
        "https://git.example.org/a b.git",
        "https://git.example.org/a.git#-oProxyCommand",
        "https://git.example.org/a.git#--upload-pack=x",
        "https://git.example.org/a.git#a..b",
        "https://git.example.org/a.git#a b",
        "https://git.example.org/a.git#" + "x" * 201,
    ],
)
def test_chat_23_other_addresses_and_options_as_refs_are_refused(address: str) -> None:
    with pytest.raises(SourceError):
        parse_clone_source(address)


def test_chat_23_a_ref_that_looks_like_an_option_is_refused_even_when_built_directly() -> None:
    with pytest.raises(SourceError):
        CloneSource("git.example.org", "https://git.example.org/a.git", "--upload-pack=x")
