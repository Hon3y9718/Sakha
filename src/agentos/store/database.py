"""Opening the local SQLite file that holds the audit log and the task records."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path


def open_private_database(path: Path, schema: str) -> sqlite3.Connection:
    """Opens the file, creating it readable only by its owner, and applies the schema.

    Raises `OSError` or `sqlite3.Error`; each store wraps them in its own error.
    """
    os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))  # the mode applies only if new
    db = sqlite3.connect(path)
    db.executescript(schema)
    return db
