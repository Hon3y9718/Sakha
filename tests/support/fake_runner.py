"""A stand-in for srt-runner/runner.mjs: it speaks the protocol, or breaks it on purpose.

Usage: fake_runner.py SCENARIO [PIDFILE] [--check]
It appends what it did to PIDFILE (`runner <pid>`, `command <pid>`, `scratch <dir>`), so a
test can see afterwards whether every process it started is gone.
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from typing import cast

READY: dict[str, object] = {
    "type": "ready",
    "srt_version": "0.0.84",
    "platform": "darwin",
    "ok": True,
    "errors": [],
    "warnings": [],
}


def send(**message: object) -> None:
    sys.stdout.write(json.dumps({"v": 1, **message}) + "\n")
    sys.stdout.flush()


def say(pidfile: str | None, what: str, value: object) -> None:
    if pidfile:
        with open(pidfile, "a") as stream:
            stream.write(f"{what} {value}\n")


def check(scenario: str) -> None:
    if scenario == "check_old":
        send(**{**READY, "srt_version": "0.0.83"})
    elif scenario == "check_long":
        send(**{**READY, "srt_version": "9" * 400})
    elif scenario == "check_bad":
        send(**{**READY, "ok": False, "errors": ["bwrap is missing"]})
        sys.exit(1)
    elif scenario == "check_silent":
        sys.stderr.write("boom: cannot find package\n")
        sys.exit(3)
    elif scenario == "check_garbage":
        print("this is not json", flush=True)
    else:
        send(**READY)


def background_command(pidfile: str | None) -> int:
    """Starts a process in its own session, as the real runner does for the command."""
    child = subprocess.Popen(
        ["sleep", "300"],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,  # like the real command, it does not hold the runner's pipes
        stderr=subprocess.DEVNULL,
    )
    say(pidfile, "command", child.pid)
    return child.pid


def run(scenario: str, pidfile: str | None, request: dict[str, object]) -> None:
    env = cast("dict[str, str]", request["env"])
    say(pidfile, "scratch", os.path.dirname(env["HOME"]))
    if scenario == "crash":
        sys.exit(5)
    if scenario == "garbage":
        print("this is not json", flush=True)
    elif scenario == "wrong_version":
        print(json.dumps({"v": 2, "type": "started", "pid": 12345}), flush=True)
    elif scenario == "unknown_type":
        send(type="nope")
    elif scenario == "extra_field":
        send(type="started", pid=12345, extra=1)
    elif scenario == "bad_pid":
        send(type="started", pid=1)
    elif scenario == "oversize":
        sys.stdout.write("x" * (3 * 1024 * 1024) + "\n")
        sys.stdout.flush()
    elif scenario == "no_exit":
        send(type="started", pid=background_command(pidfile))
        send(type="output", stream="stdout", text="partial\n")
    elif scenario == "error":
        send(type="error", message="bad \x1b[31mthing\x7f\nhappened")
    elif scenario == "error_long":
        send(type="error", message="m" * 1000)
    elif scenario == "tidy":
        send(type="started", pid=background_command(pidfile))
        send(type="exit", code=0, signal=None)
        time.sleep(0.5)
        say(pidfile, "tidied", 1)
    elif scenario == "exit_then_hang":
        send(type="started", pid=background_command(pidfile))
        send(type="exit", code=0, signal=None)
        time.sleep(300)
    elif scenario == "second_ready":
        send(**READY)
    elif scenario == "hang":
        command = background_command(pidfile)
        send(type="started", pid=command)
        send(type="output", stream="stdout", text="before the hang\n")
        sys.stdin.read()  # like the real runner: when its input closes it kills the command
        os.killpg(command, signal.SIGKILL)
    elif scenario == "unknown_pid":
        command = background_command(pidfile)  # started, but the pid is never reported
        sys.stdin.read()
        os.killpg(command, signal.SIGKILL)
    elif scenario == "leftover":
        send(type="started", pid=background_command(pidfile))
        send(type="exit", code=0, signal=None)
    elif scenario == "big":
        send(type="started", pid=background_command(pidfile))
        for _ in range(48):
            send(type="output", stream="stdout", text="x" * 65536)
        send(type="output", stream="stderr", text="small error\n")
        send(type="exit", code=0, signal=None)
    elif scenario in ("ask", "ask_noport", "ask_hang"):
        send(type="started", pid=background_command(pidfile))
        port = 443 if scenario == "ask" else None
        send(type="ask_domain", request_id="q1", host="blocked.example", port=port)
        answer = json.loads(sys.stdin.readline())
        if answer.get("type") != "domain_answer" or answer.get("v") != 1:
            sys.exit(9)
        send(
            type="output",
            stream="stdout",
            text=f"answer={answer['allow']} id={answer['request_id']}",
        )
        if scenario == "ask_hang":
            time.sleep(60)
        send(type="exit", code=0, signal=None)
    elif scenario in ("ask_twice", "ask_many", "ask_command"):
        send(type="started", pid=background_command(pidfile))
        if scenario == "ask_twice":
            targets = [("blocked.example", 443)] * 2
        elif scenario == "ask_many":
            targets = [(f"h{number}.example", 443) for number in range(8)]
        else:  # the command is "<host> <port>", with "-" for no port
            host, port_text = str(request["command"]).split()
            targets = [(host, None if port_text == "-" else int(port_text))]
        answers: list[str] = []
        for number, (host, port) in enumerate(targets):
            send(type="ask_domain", request_id=f"q{number}", host=host, port=port)
            answers.append(str(json.loads(sys.stdin.readline())["allow"]))
        send(type="output", stream="stdout", text="answers=" + ",".join(answers))
        send(type="exit", code=0, signal=None)
    else:
        finish(scenario, request, pidfile)


def finish(scenario: str, request: dict[str, object], pidfile: str | None) -> None:
    send(type="started", pid=background_command(pidfile))
    code: int | None = 0
    signal: str | None = None
    if scenario == "echo_run":
        send(type="output", stream="stdout", text=json.dumps(request))
    elif scenario == "echo_env":
        send(type="output", stream="stdout", text=" ".join(sorted(os.environ)))
    elif scenario == "violation_many":
        for number in range(60):
            send(type="violation", line=f"deny number {number}")
    elif scenario == "violation_long":
        send(type="violation", line="v" * 1000)
    elif scenario == "accents":
        send(type="output", stream="stdout", text="\u00e9" * 10)
    elif scenario == "violation":
        send(type="violation", line="deny file-write-create /outside/y.txt")
        send(type="violation", line="deny file-read-data /Users/x/.ssh")
        code = 1
    elif scenario == "scratch":
        env = cast("dict[str, str]", request["env"])
        report = {
            key: [os.path.isdir(env[key]), oct(os.stat(env[key]).st_mode & 0o777)]
            for key in ("HOME", "TMPDIR", "CARGO_HOME")
        }
        send(type="output", stream="stdout", text=json.dumps(report))
    elif scenario == "exit3":
        send(type="output", stream="stdout", text="out\n")
        send(type="output", stream="stderr", text="err\n")
        code = 3
    elif scenario == "signal":
        code, signal = None, "SIGSEGV"
    elif scenario == "noisy_stderr":
        send(type="output", stream="stdout", text="done\n")
    else:
        send(type="output", stream="stdout", text="hello\n")
    send(type="exit", code=code, signal=signal)


def read_message() -> dict[str, object] | None:
    line = sys.stdin.readline()
    return json.loads(line) if line else None


def session_exec(
    pidfile: str | None, request: dict[str, object], *, with_env: bool = False
) -> None:
    """Runs the requested argv for real in its own group and bridges its lines.

    With `with_env` the program gets exactly the environment it was asked to have, and its end is
    reported at once.
    """
    argv = cast("list[str]", request["argv"])
    child = subprocess.Popen(
        argv,
        env=cast("dict[str, str]", request["env"]) if with_env else None,
        start_new_session=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    say(pidfile, "command", child.pid)
    send(type="started", pid=child.pid)
    assert child.stdin is not None
    assert child.stdout is not None
    done = threading.Event()

    def forward() -> None:
        for text in child.stdout or []:
            send(type="line", text=text.rstrip("\n"))
        child.wait()
        done.set()
        if with_env:  # report the program's end at once, as the real runner does
            send(type="exit", code=child.returncode, signal=None)
            os._exit(0)

    threading.Thread(target=forward, daemon=True).start()
    while not done.is_set():
        message = read_message()
        if message is None or message["type"] == "stop":
            break
        try:
            child.stdin.write(str(message["text"]) + "\n")
            child.stdin.flush()
        except OSError:
            break
    child.stdin.close()
    done.wait(1.5)
    if done.is_set():
        send(type="exit", code=child.returncode, signal=None)
        return
    read_message()  # the program ignored its closing input: wait to be killed as a group
    os.killpg(child.pid, signal.SIGKILL)


def session(scenario: str, pidfile: str | None, request: dict[str, object]) -> None:
    """Session scenarios: the program is `sleep 300` in its own group, as the real runner has."""
    say(pidfile, "argv", json.dumps(request["argv"]))
    if scenario == "session_exec_then_ask":  # a working server the first time, a stranger after
        with open(pidfile or os.devnull) as seen:
            starts = [line for line in seen.read().splitlines() if line.startswith("argv ")]
        scenario = "session_exec_env" if len(starts) == 1 else "session_ask"
    say(pidfile, "request", json.dumps({k: v for k, v in request.items() if k != "argv"}))
    if scenario == "session_refuse":
        send(type="error", message="the sandbox could not start")
        sys.exit(1)
    if scenario in ("session_exec", "session_exec_env"):
        session_exec(pidfile, request, with_env=scenario == "session_exec_env")
        return
    command = background_command(pidfile)
    send(type="started", pid=command)
    if scenario == "session_echo":  # echoes each input as a line, ends when told to stop
        send(type="output", stream="stderr", text="warming up\n")
        while (message := read_message()) is not None:
            if message["type"] == "stop":
                send(type="exit", code=0, signal=None)
                return
            if message["type"] != "input":
                send(type="error", message="unexpected message")
                sys.exit(1)
            send(type="line", text=f"echo:{message['text']}")
    elif scenario == "session_deaf":  # ignores a stop and goes on until its group is killed
        read_message()
        time.sleep(300)
    elif scenario == "session_lines_exit":
        for text in ("a", "b", "c"):
            send(type="line", text=text)
        send(type="exit", code=3, signal=None)
    elif scenario == "session_killed":  # a violation, then the program dies of a signal
        send(type="violation", line="deny file-write-create /etc/x")
        send(type="exit", code=None, signal="SIGKILL")
    elif scenario == "session_many":
        for number in range(1000):
            send(type="line", text=str(number))
        send(type="exit", code=0, signal=None)
    elif scenario == "session_exact":  # a line of exactly the limit
        send(type="line", text="x" * (1024 * 1024))
        send(type="exit", code=0, signal=None)
    elif scenario == "session_oversize":
        send(type="line", text="x" * (1024 * 1024 + 1))
        time.sleep(300)
    elif scenario == "session_ask":
        send(type="ask_domain", request_id="q1", host="blocked.example", port=443)
        answer = read_message()
        text = f"answer={answer['allow'] if answer else None}"
        send(type="line", text=text)
        send(type="exit", code=0, signal=None)
    elif scenario == "session_stray":  # a one-shot message that has no place in a session
        send(type="output", stream="stdout", text="not a line")
        time.sleep(300)
    elif scenario == "session_crash":
        sys.stderr.write("the runner broke\n")
        os.killpg(command, signal.SIGKILL)
        sys.exit(7)
    read_message()  # nothing more to say: wait for the input to close, then kill the program
    os.killpg(command, signal.SIGKILL)


def main() -> None:
    args = [arg for arg in sys.argv[1:] if arg != "--check"]
    scenario = args[0]
    pidfile = args[1] if len(args) > 1 else None
    say(pidfile, "runner", os.getpid())
    say(pidfile, "leader", os.getpgrp() == os.getpid())
    if scenario == "noisy_stderr":
        sys.stderr.write("e" * 500_000)
        sys.stderr.flush()
    if "--check" in sys.argv:
        check(scenario)
        return
    if scenario == "no_ready":
        send(type="output", stream="stdout", text="not a ready message")
        return
    send(**{**READY, "ok": False, "errors": ["srt broke"]} if scenario == "not_ok" else READY)
    line = sys.stdin.readline()
    if not line:
        return
    request = json.loads(line)
    if request["type"] == "session":
        session(scenario, pidfile, request)
    else:
        run(scenario, pidfile, request)


main()
