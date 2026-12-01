"""``QueryTrace``: which catalogue query ran, with what, how many rows, how long.

One trace is emitted per catalogue query, by ``barid.store.run`` for Python and by the agent's
PostToolUse hook for MCP. It feeds the UI's "show your work" chips. It is deliberately not part
of any replay digest, so timing never changes a recording.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any

from barid.obs.log import log, record_trace

__all__ = ["TIMED_OUT", "QueryTrace", "emit", "params_digest"]

TIMED_OUT = "timed out"
"""The words Relate puts in a statement-timeout error, in Python and over MCP."""


def params_digest(params: dict[str, Any] | None) -> str:
    """``sha256:`` of the canonical JSON of the parameters: equal parameters, equal digest."""
    text = json.dumps(params or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class QueryTrace:
    """One catalogue query run."""

    query_id: str
    params_digest: str
    rows: int
    ms: float
    surface: str
    """Where it ran: ``python``, ``mcp``, ``live`` or ``ci``."""
    timed_out: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def emit(trace: QueryTrace) -> QueryTrace:
    """Log ``trace`` as ``query.trace`` (debug) and, when it timed out, ``query.timeout`` too."""
    record_trace(trace)
    log("query.trace", level="debug", **trace.to_dict())
    if trace.timed_out:
        log("query.timeout", level="warning", query_id=trace.query_id, surface=trace.surface, ms=trace.ms)
    return trace
