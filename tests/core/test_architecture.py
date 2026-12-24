"""Architecture tests: agentos.core stays at the bottom and does no I/O (PLAN.md, ARCH 1-3)."""

import json
import subprocess
import sys
from pathlib import Path
from typing import cast

CORE = Path(__file__).resolve().parents[2] / "src" / "agentos" / "core"

VIOLATIONS = """\
import socket  # flagged
import ssl  # flagged
import httpx  # flagged
from http import client  # flagged
from urllib.request import urlopen  # flagged
import sqlite3  # flagged
import shutil  # flagged
import tempfile  # flagged
from pathlib import Path  # flagged
import os  # flagged
import subprocess  # flagged
import importlib  # flagged
import logging.handlers  # flagged
import agentos.store  # flagged
from agentos.models import anthropic  # flagged
from ..tools import files  # flagged
from .. import cli  # flagged
import asyncio
import builtins
import io
import logging
open("notes.txt")  # flagged
io.open("notes.txt")  # flagged
builtins.open("notes.txt")  # flagged
asyncio.open_connection("host", 443)  # flagged
asyncio.create_subprocess_exec("ls")  # flagged
logging.FileHandler("log.txt")  # flagged
"""

ALLOWED = """\
import asyncio
import json
import logging
import re
from urllib.parse import quote

from agentos.core.ids import TaskId
from .time import Timestamp
"""


def flagged_rows(source: str, tmp_path: Path) -> set[int]:
    """Line numbers ruff reports when the core rules run over `source` inside a package."""
    package = tmp_path / "agentos" / "core"
    package.mkdir(parents=True)
    (tmp_path / "agentos" / "__init__.py").touch()
    (package / "__init__.py").touch()
    (package / "example.py").write_text(source)
    return rows(package / "example.py")


def rows(path: Path) -> set[int]:
    config = CORE / "ruff.toml"
    command = [sys.executable, "-m", "ruff", "check", "--no-cache", "--config", str(config)]
    run = subprocess.run(
        [*command, "--select", "TID251,PTH123", "--output-format", "json", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    found = cast("list[dict[str, dict[str, int]]]", json.loads(run.stdout))
    return {item["location"]["row"] for item in found}


def test_arch_1_and_2_core_has_no_forbidden_imports_or_calls() -> None:
    assert rows(CORE) == set()
    # Ruff cannot see a bare __import__ call, so look for the name itself.
    assert all("__import__" not in path.read_text() for path in CORE.glob("*.py"))


def test_arch_3_every_kind_of_violation_is_flagged(tmp_path: Path) -> None:
    expected = {i for i, line in enumerate(VIOLATIONS.splitlines(), 1) if "# flagged" in line}
    assert flagged_rows(VIOLATIONS, tmp_path) == expected


def test_arch_3_text_handling_and_core_imports_are_allowed(tmp_path: Path) -> None:
    assert flagged_rows(ALLOWED, tmp_path) == set()


def test_chat_core_may_not_import_the_skills_package(tmp_path: Path) -> None:
    source = "import agentos.skills  # flagged\nfrom agentos.skills import skill  # flagged\n"
    assert flagged_rows(source, tmp_path) == {1, 2}
