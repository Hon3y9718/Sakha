"""A minimal DevTools-protocol client: one websocket to a Chrome page, standard library only."""

import base64
import json
import os
import socket
import struct
import time
from typing import cast
from urllib.parse import urlsplit

_TEXT, _CLOSE, _PING, _PONG = 0x1, 0x8, 0x9, 0xA


class CdpError(Exception):
    """The browser answered a command with an error, or the connection ended."""


class CdpClient:
    """Sends commands and keeps every event the page sends, in order, in `events`."""

    def __init__(self, url: str, timeout: float = 15) -> None:
        parts = urlsplit(url)
        self._socket = socket.create_connection((parts.hostname or "", parts.port or 80), timeout)
        self.events: list[dict[str, object]] = []
        self._next_id = 0
        key = base64.b64encode(os.urandom(16)).decode()
        self._socket.sendall(
            (
                f"GET {parts.path} HTTP/1.1\r\nHost: {parts.netloc}\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        head = b""
        while b"\r\n\r\n" not in head:
            head += self._read(1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise CdpError(f"the browser refused the websocket: {head[:80]!r}")

    def _read(self, count: int) -> bytes:
        data = b""
        while len(data) < count:
            piece = self._socket.recv(count - len(data))
            if not piece:
                raise CdpError("the browser closed the connection")
            data += piece
        return data

    def _send(self, opcode: int, payload: bytes) -> None:
        size = len(payload)
        if size < 126:
            head = struct.pack("!BB", 0x80 | opcode, 0x80 | size)
        elif size < 65536:
            head = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, size)
        else:
            head = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, size)
        mask = os.urandom(4)
        masked = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
        self._socket.sendall(head + mask + masked)

    def _message(self) -> dict[str, object] | None:
        """The next text message, answering pings on the way."""
        text = b""
        while True:
            first, second = self._read(2)
            size = second & 0x7F
            if size == 126:
                (size,) = struct.unpack("!H", self._read(2))
            elif size == 127:
                (size,) = struct.unpack("!Q", self._read(8))
            payload = self._read(size)  # the browser never masks what it sends
            opcode = first & 0x0F
            if opcode == _CLOSE:
                raise CdpError("the browser closed the connection")
            if opcode == _PING:
                self._send(_PONG, payload)
            elif opcode != _PONG:
                text += payload
                if first & 0x80:
                    return cast("dict[str, object]", json.loads(text))

    def _receive(self, seconds: float) -> dict[str, object] | None:
        """The next message within the time, or `None` when there was none."""
        self._socket.settimeout(max(seconds, 0.01))
        try:
            first = self._socket.recv(1, socket.MSG_PEEK)
        except TimeoutError:
            return None
        if not first:
            raise CdpError("the browser closed the connection")
        self._socket.settimeout(15)  # a message has started: the rest follows at once
        return self._message()

    def call(
        self, method: str, params: dict[str, object] | None = None, timeout: float = 30
    ) -> dict[str, object]:
        """Runs one command and returns its result; events that arrive meanwhile are kept."""
        self._next_id += 1
        wanted = self._next_id
        body = {"id": wanted, "method": method, "params": params or {}}
        self._send(_TEXT, json.dumps(body).encode())
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            message = self._receive(left)
            if message is None:
                break
            if message.get("id") != wanted:
                self.events.append(message)
                continue
            if "error" in message:
                raise CdpError(f"{method}: {message['error']}")
            return cast("dict[str, object]", message.get("result", {}))
        raise CdpError(f"{method}: no answer in {timeout} seconds")

    def wait_event(self, method: str, since: int, timeout: float) -> bool:
        """Whether an event of this kind arrived after the first `since` events."""
        end = time.monotonic() + timeout
        while True:
            if any(e.get("method") == method for e in self.events[since:]):
                return True
            if (left := end - time.monotonic()) <= 0:
                return False
            message = self._receive(left)
            if message is not None:
                self.events.append(message)

    def pump(self, seconds: float) -> None:
        """Reads whatever events arrive in the next few seconds."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            message = self._receive(left)
            if message is not None:
                self.events.append(message)

    def close(self) -> None:
        self._socket.close()
