"""Structured JSON logs on stderr: one object per line, a fixed event name, named fields.

Events are dotted names (``ingest.rejected``, ``window.revised``, ``query.timeout``,
``card.fallback``) and carry fields, never free text alone, so a failure test can assert on
the event and a person can read the stream with ``jq``. The threshold comes from
``BARID_LOG_LEVEL`` (default ``info``; ``debug`` also shows every ``query.trace``).

Nothing here touches a replay digest: logs and traces are written beside a session, not in it.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

__all__ = ["Capture", "capture", "log"]

LEVELS = {"debug": 10, "info": 20, "warning": 30, "error": 40}


class Capture:
    """The events (and, in ``traces``, the query traces) logged while a ``capture()`` block ran."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.traces: list[Any] = []

    def named(self, event: str) -> list[dict[str, Any]]:
        """The captured events with this name, in order."""
        return [e for e in self.events if e["event"] == event]


_captures: list[Capture] = []


@contextmanager
def capture() -> Generator[Capture]:
    """Collect every event and trace logged inside the block (for tests and the UI's chips)."""
    seen = Capture()
    _captures.append(seen)
    try:
        yield seen
    finally:
        _captures.remove(seen)


def record_trace(trace: Any) -> None:
    """Hand a ``QueryTrace`` to the active captures."""
    for seen in _captures:
        seen.traces.append(trace)


def _threshold() -> int:
    return LEVELS.get(os.environ.get("BARID_LOG_LEVEL", "info").lower(), LEVELS["info"])


def log(event: str, /, *, level: str = "info", **fields: Any) -> dict[str, Any]:
    """Emit one event; returns the record. Fields are JSON-encoded (unknown types by ``str``)."""
    if level not in LEVELS:
        msg = f"unknown log level {level!r}"
        raise ValueError(msg)
    record: dict[str, Any] = {
        "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "level": level,
        "event": event,
        **fields,
    }
    for seen in _captures:
        seen.events.append(record)
    if LEVELS[level] >= _threshold():
        sys.stderr.write(json.dumps(record, default=str, ensure_ascii=False, separators=(",", ":")) + "\n")
    return record
