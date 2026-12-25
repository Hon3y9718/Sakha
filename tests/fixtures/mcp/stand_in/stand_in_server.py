# pyright: basic
"""Stand-in MCP server for tests: replays recorded replies from scenario files.

Usage: stand_in_server.py SCENARIO.json LOGFILE
A scenario maps a method name (plus "#cursor" for a later page) to a step:
{"replies": [...], "then": "exit" | "hang"}.
Text of the form ${ENV:NAME} in a reply becomes that environment variable (as JSON text).
A step may have a "later" step, used from the second time its method is received (also by
a later run that shares the LOGFILE).
A reply is a raw line (string), {"repeat": [text, times]} for a long line, or a JSON-RPC
message whose "id" may be "$id" (the id of the request being answered). Methods missing from
the scenario use defaults.json. LOGFILE gets one line per message received.
"""

import json
import os
import re
import signal
import sys
import time
from pathlib import Path

here = Path(__file__).parent
steps = json.loads((here / "defaults.json").read_text())
scenario = json.loads(Path(sys.argv[1]).read_text())
steps.update(scenario.get("steps", {}))
seen = {}  # how often each method came before, over every run that shares the log file
if Path(sys.argv[2]).exists():
    for earlier in Path(sys.argv[2]).read_text().splitlines():
        seen[earlier] = seen.get(earlier, 0) + 1
log = Path(sys.argv[2]).open("a", buffering=1)  # noqa: SIM115

if scenario.get("ignore_termination"):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)


def emit(reply, request_id):
    if isinstance(reply, str):
        text = reply
    elif "repeat" in reply:
        text = reply["repeat"][0] * reply["repeat"][1]
    else:
        if reply.get("id") == "$id":
            reply = {**reply, "id": request_id}
        text = json.dumps(reply)
    text = re.sub(r"\$\{ENV:(\w+)\}", lambda m: json.dumps(os.environ.get(m[1], ""))[1:-1], text)
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def well_formed(message):
    """True if the client's message has the fields the MCP specification requires."""
    params = message.get("params", {})
    if message.get("jsonrpc") != "2.0" or not isinstance(params, dict):
        return False
    if "id" in message and "params" not in message:
        return False
    if message["method"] == "initialize":
        info = params.get("clientInfo", {})
        return all(k in params for k in ("protocolVersion", "capabilities")) and all(
            k in info for k in ("name", "version")
        )
    if message["method"] == "tools/call":
        return "name" in params and "arguments" in params
    return True


if scenario.get("log_env"):
    log.write("env:" + repr(sorted(k for k in os.environ if k.startswith("AGENTOS_TEST"))) + "\n")

for line in sys.stdin:
    message = json.loads(line)
    if "method" not in message:  # the client answering one of our requests
        log.write("answer:" + json.dumps(message) + "\n")
        continue
    if not well_formed(message):
        log.write("malformed:" + line)
        sys.exit(4)
    log.write(message["method"] + "\n")
    if message["method"] == "initialize":
        log.write("init:" + json.dumps(message["params"], sort_keys=True) + "\n")
    if message["method"] == "tools/call":
        log.write("call:" + json.dumps(message["params"], sort_keys=True) + "\n")
    if message["method"] == "tools/list":
        log.write("list:" + json.dumps(message.get("params")) + "\n")
    cursor = message.get("params", {}).get("cursor")
    key = message["method"] + (f"#{cursor}" if cursor else "")
    step = steps.get(key)
    seen[key] = seen.get(key, 0) + 1
    if step is not None and seen[key] > 1 and "later" in step:
        step = step["later"]
    if step is None or "id" not in message:
        continue
    for reply in step["replies"]:
        emit(reply, message["id"])
    if step.get("then") == "exit":
        sys.exit(3)
    if step.get("then") == "hang":
        time.sleep(60)

if scenario.get("ignore_stdin_close"):
    time.sleep(60)
