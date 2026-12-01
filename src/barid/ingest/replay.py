"""Replay files: the messages a publisher sent, one per line, played back at a chosen speed.

A replay file is JSON Lines. The first line is a header (``barid_replay``) that says what was
published; every other line is one message, ``{"payload": {...}, "topic": "..."}``, whose
payload re-encodes to exactly the bytes the broker would have carried. The file lets the demo,
the tests and anyone without a broker run the live twin on the same stream.

Playback follows event time: a message is released when ``(ts - first ts) / speed`` seconds have
passed (speed 0 releases everything at once). Acknowledging is free: a replay is resumed by
position, the line through which every message's effect is durable.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from pathlib import Path
from typing import Any, TextIO

from barid.ingest.wire import Delivery, encode, reading_topic

__all__ = ["HEADER_KEY", "ReplayFeed", "ReplayWriter", "read_header"]

HEADER_KEY = "barid_replay"


class ReplayWriter:
    """A sink that appends each payload to a replay file under its topic."""

    def __init__(self, path: Path, header: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._handle: TextIO = path.open("w", encoding="utf-8")
        self._handle.write(json.dumps({HEADER_KEY: 1, **header}, sort_keys=True) + "\n")
        self.sent = 0

    def send(self, payload: Mapping[str, Any]) -> None:
        topic = reading_topic(str(payload["site"]), str(payload["stream"]))
        line = {"payload": json.loads(encode(payload)), "topic": topic}
        self._handle.write(json.dumps(line, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n")
        self.sent += 1

    def close(self) -> None:
        self._handle.close()


def read_header(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        first = json.loads(handle.readline() or "{}")
    return first if isinstance(first, dict) and HEADER_KEY in first else {}


class ReplayFeed:
    """The messages of a replay file, from the line after ``after``, released at ``speed``."""

    def __init__(
        self,
        path: Path,
        *,
        speed: float = 0.0,
        after: int | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.path = path
        self.speed = speed
        self._clock, self._sleep = clock, sleep
        self._lines = self._read(path, after)
        self._next: tuple[int, str, bytes, dt.datetime | None] | None = next(self._lines, None)
        self._origin: tuple[float, dt.datetime] | None = None

    @staticmethod
    def _read(path: Path, after: int | None) -> Generator[tuple[int, str, bytes, dt.datetime | None]]:
        with path.open(encoding="utf-8") as handle:
            for number, line in enumerate(handle):
                if not line.strip() or (after is not None and number <= after):
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    yield number, "", line.encode(), None
                    continue
                if not isinstance(record, dict) or HEADER_KEY in record:
                    continue
                message: dict[str, Any] = record  # pyright: ignore[reportUnknownVariableType]
                payload = message.get("payload")
                if isinstance(message.get("raw"), str):
                    # A message recorded as it came off the wire, valid or not.
                    yield number, str(message.get("topic", "")), str(message["raw"]).encode(), None
                    continue
                raw = encode(payload) if isinstance(payload, dict) else json.dumps(payload).encode()
                yield number, str(message.get("topic", "")), raw, _event_time(payload)

    def _due(self, at: dt.datetime | None) -> float:
        if self.speed <= 0 or at is None:
            return 0.0
        if self._origin is None:
            self._origin = (self._clock(), at)
        wall, first = self._origin
        return wall + (at - first).total_seconds() / self.speed - self._clock()

    def poll(self, timeout: float, limit: int) -> list[Delivery]:
        out: list[Delivery] = []
        deadline = self._clock() + timeout
        while self._next is not None and len(out) < limit:
            number, topic, raw, at = self._next
            wait = self._due(at)
            if wait > 0:
                if out or self._clock() + wait > deadline:
                    if not out:
                        self._sleep(max(0.0, deadline - self._clock()))
                    break
                self._sleep(wait)
            out.append(Delivery(topic=topic, payload=raw, token=number, received=self._clock()))
            self._next = next(self._lines, None)
        return out

    def ack(self, deliveries: Sequence[Delivery]) -> None:
        """Nothing to tell a file; the service records the position instead."""

    @property
    def exhausted(self) -> bool:
        return self._next is None

    @property
    def ordered(self) -> bool:
        return True

    def describe(self) -> str:
        return f"replay {self.path.name}"

    def close(self) -> None:
        self._lines.close()


def _event_time(payload: object) -> dt.datetime | None:
    if not isinstance(payload, dict):
        return None
    try:
        return dt.datetime.fromisoformat(str(payload.get("ts")).replace("Z", "+00:00"))  # pyright: ignore[reportUnknownMemberType]
    except ValueError:
        return None
