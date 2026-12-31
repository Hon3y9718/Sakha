"""`agentos pair`: pair a phone or another device, with a QR code when its address is known."""

from __future__ import annotations

import time
from collections.abc import Callable
from contextlib import closing
from ipaddress import ip_address
from urllib.parse import quote

from agentos.cli.devices import DEVICES_NAME, make_pairing_code, pairing_validity
from agentos.cli.remote import INTERRUPTED, RemoteError, check_url
from agentos.cli.startup import Env, load_config, open_home
from agentos.core.devices import DeviceKind, code_is_valid_at
from agentos.core.escape import escape_for_display
from agentos.core.qr import encode, render
from agentos.core.time import Clock, SystemClock
from agentos.store.devices import SqliteDeviceStore

POLL_SECONDS = 1.0


def _address(env: Env, server: str | None) -> str | None:
    """The address a phone can reach: the one given, or a listen address that is not loopback."""
    if server is not None:
        return check_url(server)
    listen = load_config(open_home(env)).server
    if ip_address(listen.listen).is_loopback:
        return None
    host = f"[{listen.listen}]" if ":" in listen.listen else listen.listen
    return f"http://{host}:{listen.port}"


def pair(
    env: Env,
    name: str,
    server: str | None,
    clock: Clock | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Makes a device code, shows it (and a QR code), then waits until it is used or expires."""
    clock = clock or SystemClock()
    try:
        address = _address(env, server)
    except RemoteError as error:
        env.err(str(error))
        return 2
    started = clock.now()
    code = make_pairing_code(env, name, DeviceKind.DEVICE, clock)
    shown = escape_for_display(name)
    env.out(f"pairing code for {shown}: {code}")
    env.out(pairing_validity())
    if address is None:
        env.out("for a QR code, run this again with --server and the address your phone uses")
    else:
        link = f"agentos://pair?server={quote(address, safe='')}&code={code}"
        env.out(render(encode(link.encode())))
    env.out("waiting for the device to pair (Ctrl+C stops waiting)")
    home = open_home(env)
    try:
        with closing(SqliteDeviceStore(home / DEVICES_NAME, clock)) as devices:
            while True:
                if any(d.name == name and d.paired_at >= started for d in devices.list_devices()):
                    env.out(f"{shown} is paired")
                    return 0
                if not code_is_valid_at(started, clock.now()):
                    env.err("the code expired; run agentos pair again")
                    return 1
                sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        env.out("stopped waiting; the code still works until it expires")
        return INTERRUPTED
