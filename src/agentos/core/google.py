"""AgentOS's own reading of Google's MCP servers: which tools read, which write, which never run."""

from __future__ import annotations

from enum import Enum
from urllib.parse import urlsplit

from agentos.core.derived import DerivedSource

MAX_TRIES = 3
MAX_WAIT_SECS = 30.0


class GoogleKind(Enum):
    READ = "read"
    WRITE = "write"  # offered in v1; asks every time
    BLOCKED = "blocked"  # known, never offered


_READS = {
    "gmailmcp.googleapis.com": (
        "get_draft get_message get_thread list_drafts list_filters list_labels search_threads"
    ),
    "drivemcp.googleapis.com": (
        "download_file_content get_file_metadata get_file_permissions get_shared_drive_metadata "
        "list_file_revisions list_recent_files list_shared_drives read_file_content search_files"
    ),
    "calendarmcp.googleapis.com": "get_event list_calendars list_events search_events suggest_time",
}
_WRITES = {
    "gmailmcp.googleapis.com": "create_draft update_draft",
    "drivemcp.googleapis.com": "create_file upload_file_revision copy_file",
    "calendarmcp.googleapis.com": "create_event update_event",
}
_BLOCKED = {
    "gmailmcp.googleapis.com": (
        "create_label update_label create_filter label_message label_thread unlabel_message "
        "unlabel_thread update_message_labels trash_message trash_thread untrash_message "
        "untrash_thread mark_message_spam mark_thread_spam unmark_message_spam "
        "unmark_thread_spam apply_sensitive_message_label apply_sensitive_thread_label "
        "send_message forward reply"
    ),
    "drivemcp.googleapis.com": (
        "update_file add_comment_reply resolve_comment_thread request_access share_file trash_file"
    ),
    "calendarmcp.googleapis.com": "respond_to_event delete_event",
}

_NEVER_WORDS = ("send", "share", "permission", "public", "forward", "reply")

_TABLE: dict[str, dict[str, GoogleKind]] = {
    host: {
        **dict.fromkeys(_READS[host].split(), GoogleKind.READ),
        **dict.fromkeys(_WRITES[host].split(), GoogleKind.WRITE),
        **dict.fromkeys(_BLOCKED[host].split(), GoogleKind.BLOCKED),
    }
    for host in _READS
}
GOOGLE_HOSTS = frozenset(_TABLE)
_SOURCES = {
    "gmailmcp.googleapis.com": DerivedSource.GOOGLE_GMAIL,
    "drivemcp.googleapis.com": DerivedSource.GOOGLE_DRIVE,
    "calendarmcp.googleapis.com": DerivedSource.GOOGLE_CALENDAR,
}


def derived_source(host: str) -> DerivedSource:
    """What data a task derived from a Google host's tools is tagged as."""
    return _SOURCES[host]


def google_host(url: str | None) -> str | None:
    """The Google MCP host a server address points at (https, exactly one of the three), or None."""
    if url is None:
        return None
    parts = urlsplit(url)
    host = parts.hostname
    return host if parts.scheme == "https" and host in GOOGLE_HOSTS else None


def google_kind(host: str, tool: str) -> GoogleKind:
    """How AgentOS treats a tool of a Google host; one not in the table is a write.

    A new tool whose name says it sends, shares or makes things public is blocked, not a write.
    """
    known = _TABLE[host].get(tool)
    if known is not None:
        return known
    if any(word in tool for word in _NEVER_WORDS):
        return GoogleKind.BLOCKED
    return GoogleKind.WRITE


def retry_wait(attempt: int, retry_after: float | None) -> float:
    """Seconds to wait after the `attempt`th try (1-based) was rate limited."""
    if retry_after is None:
        return float(min(2 ** (attempt - 1), MAX_WAIT_SECS))
    return min(max(retry_after, 0.0), MAX_WAIT_SECS)
