"""Observability: structured JSON logs and one ``QueryTrace`` per catalogue query (ADR 0023).

Lowest layer: every package may import it, and it imports nothing of Barid's.
"""

from barid.obs.log import Capture, capture, log
from barid.obs.trace import TIMED_OUT, QueryTrace, emit, params_digest

__all__ = ["TIMED_OUT", "Capture", "QueryTrace", "capture", "emit", "log", "params_digest"]
