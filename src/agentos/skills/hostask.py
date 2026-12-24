"""The host question and the update header for fetched skills (docs/PLAN.md, CHAT 13 and 15)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from agentos.skills.fetch import MAX_REDIRECTS, FetchedSkill, FetchError, HostNotApproved
from agentos.skills.sources import Source, hosts_to_contact


def hosts_question(hosts: tuple[str, ...]) -> str:
    """What the first question says: every host that will be contacted, and that no is safe."""
    return (
        f"This will connect to: {', '.join(sorted(hosts))}.\n"
        "Nothing is downloaded unless you say yes."
    )


def redirect_question(host: str) -> str:
    return f"The download was sent on to {host}, which you have not approved. Connect to it?"


async def fetch_approved(
    source: Source,
    ask: Callable[[str, str], Awaitable[bool]],
    fetch: Callable[[frozenset[str]], Awaitable[FetchedSkill | None]],
) -> FetchedSkill | None:
    """Fetches `source` once the user approved its hosts; None if they refused or it was cancelled.

    A redirect to a host nobody approved asks about that host and starts the fetch again; the
    approved hosts live only for this call.
    """
    approved = set(hosts_to_contact(source))
    if not await ask("Connect to these hosts?", hosts_question(tuple(approved))):
        return None
    while True:
        try:
            return await fetch(frozenset(approved))
        except HostNotApproved as redirect:
            if len(approved) >= len(hosts_to_contact(source)) + MAX_REDIRECTS:
                raise FetchError("the download was sent on to too many other hosts") from None
            if not await ask("Connect to another host?", redirect_question(redirect.host)):
                return None
            approved.add(redirect.host)


def update_header(
    old_commit: str | None, new_commit: str | None, old_hash: str, new_hash: str
) -> str:
    """The lines an update review starts with: what the skill was and what it would become."""
    if new_commit is not None:
        return f"Update from commit {old_commit} to commit {new_commit}\n"
    return f"Update from hash {old_hash} to hash {new_hash}\n"
