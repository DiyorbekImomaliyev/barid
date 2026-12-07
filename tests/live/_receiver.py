"""A notice receiver on this machine (127.0.0.1 only): keeps every POST and answers as it is told.

The notice tests run one per test. To try notices by hand, run it in one terminal and point
``barid live demo --notify-webhook`` at the URL it prints; with a secret, it checks each signature::

    BARID_NOTIFY_SECRET=s3cret uv run python tests/live/_receiver.py 8787
"""

from __future__ import annotations

import contextlib
import hmac
import json
import os
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import TracebackType

from barid.live.notices import NOTIFY_SECRET_ENV, SIGNATURE_HEADER, sign


@dataclass(frozen=True, slots=True)
class Received:
    path: str
    headers: dict[str, str]
    """Names in lower case: HTTP names are case-insensitive, and clients spell them differently."""
    body: bytes


class Receiver:
    """``answers[n]`` is the status of the n-th POST (the last one repeats); ``hang`` holds each one
    unanswered until the receiver stops, as a receiver that accepts and never replies."""

    def __init__(
        self,
        answers: Sequence[int] = (200,),
        *,
        hang: bool = False,
        port: int = 0,
        seen: Callable[[Received], None] | None = None,
    ) -> None:
        self.answers = list(answers)
        self.received: list[Received] = []
        self._lock = threading.Lock()
        self._release = threading.Event()
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                got = Received(self.path, {k.lower(): v for k, v in self.headers.items()}, body)
                with receiver._lock:
                    receiver.received.append(got)
                    n = len(receiver.received)
                if seen is not None:
                    seen(got)
                if hang:
                    receiver._release.wait()
                status = receiver.answers[min(n, len(receiver.answers)) - 1]
                self.send_response(status)
                if 300 <= status < 400:
                    self.send_header("Location", "https://elsewhere.example/hook")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        """A URL whose path holds a token, as a chat tool's incoming webhook does."""
        return f"http://127.0.0.1:{self.server.server_port}/hooks/T0/B0/token-in-the-path"

    def __enter__(self) -> Receiver:
        self._thread.start()
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self._release.set()
        self.server.shutdown()
        self.server.server_close()


def _show(secret: bytes | None) -> Callable[[Received], None]:
    def show(got: Received) -> None:
        notice = json.loads(got.body)
        given = got.headers.get(SIGNATURE_HEADER.lower())
        if secret is None:
            check = "unsigned here: set the same secret to check signatures"
        elif given is not None and hmac.compare_digest(given, sign(secret, got.body)):
            check = "signature checks"
        else:
            check = "SIGNATURE DOES NOT CHECK"
        print(f"{notice['id']} ({check})\n  {notice['text']}", flush=True)

    return show


if __name__ == "__main__":
    key = os.environ.get(NOTIFY_SECRET_ENV)
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8787
    with Receiver(port=port, seen=_show(key.encode() if key else None)) as r:
        print(f"listening on {r.url}; Ctrl-C to stop", flush=True)
        with contextlib.suppress(KeyboardInterrupt):
            threading.Event().wait()
