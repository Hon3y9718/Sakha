"""A stand-in server for the daemon tests: `python fake_server.py HOME MODE`.

Modes: `ok` takes the lock, says it is ready and waits for SIGTERM; `early` prints and exits 3;
`never` waits for SIGTERM without taking the lock.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from agentos.cli.daemon import ServerLock

home, mode = Path(sys.argv[1]), sys.argv[2]
print("out line", os.getpid(), flush=True)
print("err \x1b[31mline", file=sys.stderr, flush=True)
if mode == "early":
    sys.exit(3)
if mode == "ok":
    lock = ServerLock.acquire(home)
    lock.record("127.0.0.1", 8123, time.time(), "9.9")
time.sleep(60)
