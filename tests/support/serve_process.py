"""Runs `agentos serve` in this process with a model that never answers and the fake runner.

Usage: python -m tests.support.serve_process HOME
"""

import sys
from pathlib import Path

from agentos.cli.commands import run_cli
from agentos.cli.startup import Env
from tests.support.keychain import FakeKeychain
from tests.support.replies import Held, text_reply
from tests.support.terminal import FAKE_RUNNER, KEY


def main(home: Path) -> int:
    env = Env(
        environ={"AGENTOS_HOME": str(home), "OPENAI_API_KEY": KEY},
        user_home=home.parent,
        cwd=home.parent,
        interactive=False,
        ask=input,
        ask_secret=input,
        read_stdin=sys.stdin.read,
        out=print,
        err=lambda text: print(text, file=sys.stderr, flush=True),
        keychain=FakeKeychain(),
        transport=Held(text_reply("never sent")),
        trash=lambda _path: None,
        runner_command=[sys.executable, FAKE_RUNNER, "check_ok"],
    )
    return run_cli(["serve", "--foreground"], env)


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
