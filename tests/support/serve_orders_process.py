"""Runs `agentos serve` in this process with a scripted model, for tests of standing orders.

Usage: python -m tests.support.serve_orders_process HOME MODE [FILE]
MODE is `delete` (the model asks to delete FILE, then says done), `hang` (it never answers) or
`fail` (the network is down).
"""

import sys
from pathlib import Path

from agentos.cli.commands import run_cli
from agentos.cli.startup import Env
from tests.support.keychain import FakeKeychain
from tests.support.replies import Held, InOrder, text_reply, tool_call_reply
from tests.support.terminal import FAKE_RUNNER, KEY
from tests.support.transport import FixtureTransport


def main(home: Path, mode: str, file: str) -> int:
    transports = {
        "delete": lambda: InOrder(tool_call_reply("delete_file", path=file), text_reply("done")),
        "hang": lambda: Held(text_reply("never sent")),
        "fail": lambda: FixtureTransport(fails=True),
    }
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
        transport=transports[mode](),
        trash=lambda _path: None,
        runner_command=[sys.executable, FAKE_RUNNER, "check_ok"],
    )
    return run_cli(["serve", "--foreground"], env)


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]), sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else ""))
