"""Data derived from Google: a source tag and a 30-day time to live (no I/O)."""

from __future__ import annotations

from enum import Enum

from agentos.core.time import Timestamp

DERIVED_TTL_MILLIS = 30 * 24 * 60 * 60 * 1000


class DerivedSource(Enum):
    """Where stored data was derived from."""

    GOOGLE_GMAIL = "google_gmail"
    GOOGLE_DRIVE = "google_drive"
    GOOGLE_CALENDAR = "google_calendar"


def expires_at(marked_at: Timestamp) -> Timestamp:
    """When data derived at `marked_at` must be gone."""
    return Timestamp(marked_at.millis + DERIVED_TTL_MILLIS)


def is_expired(expiry: Timestamp, now: Timestamp) -> bool:
    """Whether data that expires at `expiry` is gone at `now`."""
    return now >= expiry
