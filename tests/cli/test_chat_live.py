"""The real `agentos` command in a pseudo-terminal (docs/PLAN.md, APP 1, 12). Run with `-m live`."""

import os
import pty
import select
import subprocess
import sys
import time
from pathlib import Path

import keyring
import pytest

from agentos.cli.secrets import LayeredSecretStore
from agentos.core.secrets import SecretError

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


# LIVE 4: the real command with a real model


def test_live_4_the_real_chat_answers_a_real_question_and_leaves_cleanly_with_no_key_shown(
    tmp_path: Path,
) -> None:
    project = Path(__file__).resolve().parents[2]
    store = LayeredSecretStore(
        environ=os.environ, dotenv=project / ".env", keychain=keyring, warn=lambda _t: None
    )
    try:
        key = store.get("GEMINI_API_KEY").reveal()
    except SecretError:
        pytest.skip("no GEMINI_API_KEY in the environment, the development .env or the keychain")
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    (home / "config.toml").write_text(
        'model = "gemini:gemini-2.5-flash"\nmode = "development"\n[shell]\nenabled = false\n'
    )
    (home / "config.toml").chmod(0o600)
    master, slave = pty.openpty()
    env = {k: v for k, v in os.environ.items() if k != "GEMINI_API_KEY"}
    process = subprocess.Popen(
        [sys.executable, "-c", CODE],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env={**env, "AGENTOS_HOME": str(home)},
        cwd=project,
        close_fds=True,
    )
    os.close(slave)
    shown = b""
    try:
        shown += read_until(master, b"Welcome", 30)
        assert b"Welcome" in shown
        os.write(master, b"What is 7 times 8? Reply with only the number.\r")
        shown += read_until(master, b"56", 90)
        if b"model call failed" in shown:  # the provider's side, not the program's
            pytest.skip("the provider refused or limited the request: " + _why(shown))
        assert b"56" in shown.rsplit(b"Welcome", 1)[-1]
        time.sleep(1.0)
        os.write(master, b"\x03")
        time.sleep(0.4)
        os.write(master, b"\x03")
        shown += read_until(master, b"1 task ran this session.", 20)
        assert process.wait(timeout=20) == 0
        assert b"1 task ran this session." in shown
    finally:
        if process.poll() is None:
            process.kill()
        os.close(master)
    assert key.encode() not in shown


def _why(shown: bytes) -> str:
    """The reason the screen gave for a failed model call, if it gave one."""
    start = shown.rfind(b"model call failed")
    return shown[start : start + 40].decode("utf-8", "replace").split("\x1b")[0]
