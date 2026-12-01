"""An in-process MQTT 3.1.1 broker, enough to test the live twin without a network service.

It speaks what Paho uses here: CONNECT (clean or persistent session), PUBLISH at QoS 0 and 1,
PUBACK, SUBSCRIBE with ``+`` and ``#``, UNSUBSCRIBE, PINGREQ and DISCONNECT. A persistent
session outlives its connection and the broker itself: :meth:`Broker.stop` drops every
connection and stops listening (a broker going down with its sessions saved), and
:meth:`Broker.start` listens again on the same port. A QoS 1 message sent to a subscriber stays
in flight until it is acknowledged and is sent again, marked as a duplicate, when the session
reconnects; messages for a session that is offline wait for it.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from collections import deque
from dataclasses import dataclass, field

CONNECT, CONNACK, PUBLISH, PUBACK = 1, 2, 3, 4
SUBSCRIBE, SUBACK, UNSUBSCRIBE, UNSUBACK = 8, 9, 10, 11
PINGREQ, PINGRESP, DISCONNECT = 12, 13, 14


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        byte, n = n % 128, n // 128
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _packet(first: int, body: bytes) -> bytes:
    return bytes([first]) + _varint(len(body)) + body


def _string(text: str) -> bytes:
    raw = text.encode()
    return len(raw).to_bytes(2, "big") + raw


def _read_string(body: bytes, at: int) -> tuple[str, int]:
    size = int.from_bytes(body[at : at + 2], "big")
    return body[at + 2 : at + 2 + size].decode(), at + 2 + size


def matches(topic_filter: str, topic: str) -> bool:
    wanted, levels = topic_filter.split("/"), topic.split("/")
    for i, part in enumerate(wanted):
        if part == "#":
            return True
        if i >= len(levels) or (part not in ("+", levels[i])):
            return False
    return len(wanted) == len(levels)


@dataclass
class Session:
    client_id: str
    persistent: bool
    subscriptions: dict[str, int] = field(default_factory=dict[str, int])
    inflight: dict[int, tuple[str, bytes]] = field(default_factory=dict[int, tuple[str, bytes]])
    waiting: deque[tuple[str, bytes, int]] = field(default_factory=deque[tuple[str, bytes, int]])
    writer: asyncio.StreamWriter | None = None
    next_mid: int = 0
    delivered: int = 0
    acked: int = 0

    def mid(self) -> int:
        while True:
            self.next_mid = self.next_mid % 65535 + 1
            if self.next_mid not in self.inflight:
                return self.next_mid


class Broker:
    """Runs on its own thread; every call from a test is thread-safe."""

    def __init__(self) -> None:
        self.port = 0
        self.sessions: dict[str, Session] = {}
        self.received = 0
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()

    @property
    def address(self) -> str:
        return f"127.0.0.1:{self.port}"

    def _call(self, coroutine: object) -> object:
        return asyncio.run_coroutine_threadsafe(coroutine, self._loop).result(timeout=10)  # type: ignore[arg-type]

    def start(self) -> Broker:
        self._call(self._start())
        return self

    def stop(self) -> None:
        """Go down: drop every connection and stop listening; sessions are kept, as if saved."""
        self._call(self._stop())

    def close(self) -> None:
        self.stop()
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)

    def subscribed(self, client_id: str) -> bool:
        session = self.sessions.get(client_id)
        return bool(session and session.subscriptions and session.writer)

    def inflight(self, client_id: str) -> int:
        session = self.sessions.get(client_id)
        return len(session.inflight) + len(session.waiting) if session else 0

    async def _start(self) -> None:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]

    async def _stop(self) -> None:
        if self._server is not None:
            self._server.close()
            for writer in list(self._writers):
                writer.transport.abort()
            await self._server.wait_closed()
            self._server = None
        for session in self.sessions.values():
            session.writer = None

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writers.add(writer)
        session: Session | None = None
        try:
            while True:
                first = (await reader.readexactly(1))[0]
                length, shift = 0, 0
                while True:
                    byte = (await reader.readexactly(1))[0]
                    length += (byte & 0x7F) << shift
                    shift += 7
                    if not byte & 0x80:
                        break
                body = await reader.readexactly(length)
                if first >> 4 == CONNECT:
                    session = self._connect(body, writer)
                elif session is None or not self._handle(session, first, body, writer):
                    break
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self._writers.discard(writer)
            if session is not None and session.writer is writer:
                session.writer = None
                if not session.persistent:
                    self.sessions.pop(session.client_id, None)
            with contextlib.suppress(Exception):
                writer.close()

    def _handle(self, session: Session, first: int, body: bytes, writer: asyncio.StreamWriter) -> bool:
        """Answer one packet on a connected session; False when the client disconnects."""
        kind = first >> 4
        if kind == PUBLISH:
            self._publish(first, body, writer)
        elif kind == PUBACK:
            if session.inflight.pop(int.from_bytes(body[:2], "big"), None) is not None:
                session.acked += 1
            self._drain(session)
        elif kind == SUBSCRIBE:
            self._subscribe(session, body, writer)
        elif kind == UNSUBSCRIBE:
            at = 2
            while at < len(body):
                topic, at = _read_string(body, at)
                session.subscriptions.pop(topic, None)
            writer.write(_packet(UNSUBACK << 4, body[:2]))
        elif kind == PINGREQ:
            writer.write(_packet(PINGRESP << 4, b""))
        return kind != DISCONNECT

    def _connect(self, body: bytes, writer: asyncio.StreamWriter) -> Session:
        _, at = _read_string(body, 0)
        flags = body[at + 1]
        client_id, _ = _read_string(body, at + 4)
        clean = bool(flags & 0x02)
        old = self.sessions.get(client_id)
        if old is not None and old.writer is not None:
            old.writer.transport.abort()
        present = old is not None and not clean
        session = old if present and old is not None else Session(client_id, persistent=not clean)
        self.sessions[client_id] = session
        session.writer = writer
        writer.write(_packet(CONNACK << 4, bytes([1 if present else 0, 0])))
        for mid, (topic, payload) in sorted(session.inflight.items()):
            writer.write(
                _packet(PUBLISH << 4 | 0x08 | 0x02, _string(topic) + mid.to_bytes(2, "big") + payload)
            )
        self._drain(session)
        return session

    def _publish(self, first: int, body: bytes, writer: asyncio.StreamWriter) -> None:
        qos = (first >> 1) & 0x03
        topic, at = _read_string(body, 0)
        if qos:
            mid = int.from_bytes(body[at : at + 2], "big")
            at += 2
            writer.write(_packet(PUBACK << 4, mid.to_bytes(2, "big")))
        self.received += 1
        payload = body[at:]
        for session in self.sessions.values():
            granted = [q for f, q in session.subscriptions.items() if matches(f, topic)]
            if granted:
                session.waiting.append((topic, payload, min(qos, max(granted))))
                self._drain(session)

    def _subscribe(self, session: Session, body: bytes, writer: asyncio.StreamWriter) -> None:
        mid, at = int.from_bytes(body[:2], "big"), 2
        codes = bytearray()
        while at < len(body):
            topic, at = _read_string(body, at)
            qos = min(body[at], 1)
            at += 1
            session.subscriptions[topic] = qos
            codes.append(qos)
        writer.write(_packet(SUBACK << 4, mid.to_bytes(2, "big") + bytes(codes)))

    def _drain(self, session: Session) -> None:
        writer = session.writer
        while writer is not None and session.waiting:
            topic, payload, qos = session.waiting.popleft()
            session.delivered += 1
            if qos == 0:
                writer.write(_packet(PUBLISH << 4, _string(topic) + payload))
                continue
            mid = session.mid()
            session.inflight[mid] = (topic, payload)
            writer.write(_packet(PUBLISH << 4 | 0x02, _string(topic) + mid.to_bytes(2, "big") + payload))
