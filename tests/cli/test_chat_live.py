"""The real `agentos` command in a pseudo-terminal (docs/PLAN.md, APP 1, 12). Run with `-m live`."""

import os
import pty
import select
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.live

CODE = "from agentos.cli import main; raise SystemExit(main())"
CONFIG = 'model = "openai:gpt-test"\n[shell]\nenabled = false\n'


def read_until(fd: int, needle: bytes, seconds: float) -> bytes:
    """Reads what the terminal shows until `needle` appears or time runs out."""
    seen = b""
    end = time.monotonic() + seconds
    while needle not in seen and time.monotonic() < end:
        if select.select([fd], [], [], 0.2)[0]:
            try:
                seen += os.read(fd, 65536)
            except OSError:
                break
    return seen


def test_app_1_live_the_real_command_opens_the_chat_and_ctrl_c_twice_leaves_cleanly(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    (home / "config.toml").write_text(CONFIG)
    (home / "config.toml").chmod(0o600)
    master, slave = pty.openpty()
    env = {
        **os.environ,
        "AGENTOS_HOME": str(home),
        "OPENAI_API_KEY": "sk-test-0123456789abcdef0123456789",
    }
    process = subprocess.Popen(
        [sys.executable, "-c", CODE],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env=env,
        cwd=tmp_path,
        close_fds=True,
    )
    os.close(slave)
    try:
        screen = read_until(master, b"Welcome", 30)  # styled text is not one unbroken string
        assert b"Welcome" in screen
        os.write(master, b"\x03")
        time.sleep(0.4)
        os.write(master, b"\x03")
        rest = read_until(master, b"No tasks ran this session.", 15)
        assert process.wait(timeout=15) == 0
        assert b"No tasks ran this session." in rest
    finally:
        if process.poll() is None:
            process.kill()
        os.close(master)
