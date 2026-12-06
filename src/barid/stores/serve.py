"""Serve a store to other tools: loopback only, read-only, with statement timeouts.

``relate serve`` hosts the Neo4j HTTP Query API v2 and Bolt on one open store, so anything that
speaks to Neo4j (Neo4j Browser or Console, cypher-shell, a driver, ``curl``) can read a Barid
store without Barid. Barid serves it one way only:

* on 127.0.0.1, never another interface: ``relate serve`` has no TLS;
* read-only: a ``.rl`` bundle as a snapshot taken at start (Relate cannot follow a bundle), a
  folder store ``--read-only=live``, so readers follow its one writer's commits as they land (the
  live twin's ``stores/work/live/<id>/<id>``); every write is refused;
* ``--safe``: an unbounded read or another shape an agent tends to get wrong is refused, as it is
  for the agent's own tools (every catalogue query is written to pass);
* a statement budget (``timeout_s``) a request can lower and a ceiling (``ceiling_s``) no
  request can raise: over HTTP ``maxExecutionTime`` in seconds, over Bolt ``tx_timeout``.

Each run makes its own password and hands it to the server in its environment (``RELATE_AUTH``),
never on its command line, so it stays out of the process list and no token file is written
beside the store.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import IO, Any

from barid.paths import bundle_path
from barid.store import relate_cli
from barid.stores.registry import STORES

__all__ = [
    "CEILING_S",
    "DATABASE",
    "DEFAULT_BOLT_PORT",
    "DEFAULT_HTTP_PORT",
    "LOOPBACK",
    "TIMEOUT_S",
    "QueryError",
    "Server",
    "Serving",
    "query",
    "resolve_store",
]

LOOPBACK = "127.0.0.1"
DATABASE = "neo4j"
"""The database name in the HTTP Query API's path; the one store served answers to it."""
DEFAULT_HTTP_PORT, DEFAULT_BOLT_PORT = 7474, 7687
"""Neo4j's own ports, so Neo4j Browser and cypher-shell connect with their defaults."""
TIMEOUT_S, CEILING_S = 10, 30
"""A statement's default budget, and the most any request may ask for, in seconds."""
USER = "barid"


class QueryError(RuntimeError):
    """The server answered a statement with an error (its HTTP status and Neo4j status code)."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code, self.message = status, code, message


def resolve_store(store: str, root: Path) -> Path:
    """A registry id's bundle (``stores/<id>.rl``), else the path given: a bundle or folder store."""
    path = bundle_path(root, store) if store in STORES else Path(store)
    if not path.exists():
        msg = (
            f"no store at {path}; build it (`barid stores build <id>`) or give a .rl bundle or a folder store"
        )
        raise FileNotFoundError(msg)
    return path.resolve()


@dataclass(frozen=True, slots=True)
class Serving:
    """What to serve and where; ``password`` is None when auth is off."""

    store: Path
    http_port: int = DEFAULT_HTTP_PORT
    bolt_port: int | None = DEFAULT_BOLT_PORT
    timeout_s: int = TIMEOUT_S
    ceiling_s: int = CEILING_S
    password: str | None = field(default_factory=lambda: secrets.token_urlsafe(18), repr=False)

    @property
    def live(self) -> bool:
        """A folder store is followed live; a bundle is a snapshot."""
        return self.store.is_dir()

    @property
    def user(self) -> str | None:
        return USER if self.password is not None else None

    @property
    def http(self) -> str:
        return f"http://{LOOPBACK}:{self.http_port}"

    @property
    def query_url(self) -> str:
        return f"{self.http}/db/{DATABASE}/query/v2"

    @property
    def bolt(self) -> str | None:
        return None if self.bolt_port is None else f"bolt://{LOOPBACK}:{self.bolt_port}"

    def argv(self) -> list[str]:
        if not 0 < self.timeout_s <= self.ceiling_s:
            msg = (
                f"the timeout ({self.timeout_s} s) must be positive and at most the ceiling "
                f"({self.ceiling_s} s)"
            )
            raise ValueError(msg)
        argv = [relate_cli(), "serve", "--database", str(self.store), "--host", LOOPBACK]
        argv += ["--http", str(self.http_port)]
        if self.bolt_port is not None:
            argv += ["--bolt", str(self.bolt_port)]
        return [
            *argv,
            "--read-only=live" if self.live else "--read-only",
            "--safe",
            "--query-timeout-secs",
            str(self.timeout_s),
            "--query-timeout-max-secs",
            str(self.ceiling_s),
        ]

    def env(self) -> dict[str, str]:
        auth = "none" if self.password is None else f"{USER}:{self.password}"
        return {**os.environ, "DO_NOT_TRACK": "1", "RELATE_AUTH": auth}

    def authorization(self) -> str | None:
        """The HTTP Basic ``Authorization`` header value, or None when auth is off."""
        if self.password is None:
            return None
        return "Basic " + base64.b64encode(f"{USER}:{self.password}".encode()).decode()


class Server:
    """A running ``relate serve``: a context manager that starts it, waits until it answers, and
    stops it (SIGTERM, then SIGKILL after ``grace_s``) on the way out."""

    def __init__(self, serving: Serving, *, log: IO[str] | int | None = None, ready_s: float = 30.0) -> None:
        self.serving = serving
        self._log = log
        self._ready_s = ready_s
        self._process: subprocess.Popen[str] | None = None

    @property
    def pid(self) -> int | None:
        return None if self._process is None else self._process.pid

    def start(self) -> Serving:
        self._process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            self.serving.argv(),
            env=self.serving.env(),
            stdin=subprocess.DEVNULL,
            stdout=self._log,
            stderr=subprocess.STDOUT if self._log is not None else None,
            text=True,
        )
        deadline = time.monotonic() + self._ready_s
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                msg = f"relate serve exited with {self._process.returncode} before it answered (port taken?)"
                raise RuntimeError(msg)
            try:
                with urllib.request.urlopen(f"{self.serving.http}/", timeout=2):  # noqa: S310 - loopback http
                    return self.serving
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                time.sleep(0.1)
        self.stop()
        msg = f"relate serve did not answer on {self.serving.http} within {self._ready_s:g} s"
        raise TimeoutError(msg)

    def wait(self) -> int:
        """Block until the server exits (Ctrl-C stops it); returns its exit code."""
        if self._process is None:
            return 0
        return self._process.wait()

    def stop(self, grace_s: float = 10.0) -> int | None:
        process, self._process = self._process, None
        if process is None:
            return None
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=grace_s)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        return process.returncode

    def __enter__(self) -> Serving:
        return self.start()

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.stop()


def query(
    serving: Serving, statement: str, params: dict[str, Any] | None = None, *, timeout_s: int | None = None
) -> list[dict[str, Any]]:
    """Run one statement over the HTTP Query API; rows as dicts, values in plain JSON (a date is
    its ISO string). ``timeout_s`` asks for a budget other than the server's default."""
    body: dict[str, Any] = {"statement": statement, "parameters": params or {}}
    if timeout_s is not None:
        body["maxExecutionTime"] = timeout_s
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if (authorization := serving.authorization()) is not None:
        headers["Authorization"] = authorization
    request = urllib.request.Request(  # noqa: S310 - loopback http
        serving.query_url, data=json.dumps(body).encode(), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=serving.ceiling_s + 5) as response:  # noqa: S310
            answer = json.loads(response.read())
    except urllib.error.HTTPError as error:
        problems = json.loads(error.read() or b"{}").get("errors") or [{}]
        raise QueryError(
            error.code, str(problems[0].get("code", "")), str(problems[0].get("message", error.reason))
        ) from None
    fields = answer["data"]["fields"]
    return [dict(zip(fields, values, strict=True)) for values in answer["data"]["values"]]
