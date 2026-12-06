"""``barid stores serve``: a store over the HTTP Query API and Bolt, loopback, read-only, timed.

Each test starts ``relate serve`` on free ports and stops it. Bolt is spoken by the small client
below (handshake, HELLO/LOGON, RUN, PULL and PackStream): enough to check the surface without a
Neo4j driver, which is not a dependency.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate

from barid.catalog import Catalog
from barid.store import clone
from barid.stores.serve import LOOPBACK, QueryError, Server, Serving, query, resolve_store

REPO = Path(__file__).resolve().parents[2]
PORTFOLIO = REPO / "stores" / "qa-doh-portfolio.rl"
CATALOG = Catalog.load(REPO / "queries")
SLOW = "UNWIND range(1, 100000000) AS x WITH x WHERE x < 0 RETURN count(x) AS n"

pytestmark = [
    pytest.mark.skipif(
        shutil.which("relate") is None and "RELATE_BIN" not in os.environ, reason="no relate CLI"
    ),
    pytest.mark.skipif(not PORTFOLIO.exists(), reason="portfolio store not built"),
]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind((LOOPBACK, 0))
        return int(s.getsockname()[1])


def _in_process(store: Path, statement: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    db = relate.connect(str(store), read_only=True)
    try:
        return [dict(r) for r in db.execute(statement, params).fetchall()]
    finally:
        db.close()


def _closed(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex((LOOPBACK, port)) != 0


# --- Just enough Bolt -----------------------------------------------------------------------------

_EPOCH = dt.date(1970, 1, 1)


def _pack(value: Any) -> bytes:  # noqa: PLR0911 - one return per type
    if value is None:
        return b"\xc0"
    if isinstance(value, bool):
        return b"\xc3" if value else b"\xc2"
    if isinstance(value, int):
        if -16 <= value < 128:
            return struct.pack(">b", value)
        for marker, fmt in ((0xC8, ">b"), (0xC9, ">h"), (0xCA, ">i"), (0xCB, ">q")):
            try:
                return bytes([marker]) + struct.pack(fmt, value)
            except struct.error:
                continue
    if isinstance(value, float):
        return b"\xc1" + struct.pack(">d", value)
    if isinstance(value, str):
        data = value.encode()
        return _sized(len(data), 0x80, 0xD0) + data
    if isinstance(value, list):
        items: list[Any] = value
        return _sized(len(items), 0x90, 0xD4) + b"".join(_pack(v) for v in items)
    if isinstance(value, dict):
        pairs: dict[str, Any] = value
        return _sized(len(pairs), 0xA0, 0xD8) + b"".join(_pack(k) + _pack(v) for k, v in pairs.items())
    msg = f"cannot pack {value!r}"
    raise TypeError(msg)


def _sized(n: int, tiny: int, sized: int) -> bytes:
    if n < 16:
        return bytes([tiny + n])
    if n < 0x100:
        return bytes([sized, n])
    return (
        bytes([sized + 1]) + struct.pack(">H", n)
        if n < 0x10000
        else bytes([sized + 2]) + struct.pack(">I", n)
    )


def _unpack(buf: bytes, i: int) -> tuple[Any, int]:  # noqa: PLR0911 - one return per type
    m = buf[i]
    i += 1
    if m < 0x80 or m >= 0xF0:
        return struct.unpack(">b", bytes([m]))[0], i
    kind, n = m & 0xF0, m & 0x0F
    sizes = {0xD0: (">B", 1), 0xD1: (">H", 2), 0xD2: (">I", 4), 0xD4: (">B", 1), 0xD5: (">H", 2)}
    sizes |= {0xD6: (">I", 4), 0xD8: (">B", 1), 0xD9: (">H", 2), 0xDA: (">I", 4)}
    if m in sizes:
        fmt, width = sizes[m]
        n = struct.unpack(fmt, buf[i : i + width])[0]
        i += width
        kind = {0xD0: 0x80, 0xD4: 0x90, 0xD8: 0xA0}[m & 0xFC]
    if kind == 0x80:
        return buf[i : i + n].decode(), i + n
    if kind == 0x90:
        out: list[Any] = []
        for _ in range(n):
            item, i = _unpack(buf, i)
            out.append(item)
        return out, i
    if kind == 0xA0:
        mapping: dict[str, Any] = {}
        for _ in range(n):
            key, i = _unpack(buf, i)
            mapping[key], i = _unpack(buf, i)
        return mapping, i
    if kind == 0xB0:
        tag = buf[i]
        i += 1
        fields: list[Any] = []
        for _ in range(n):
            item, i = _unpack(buf, i)
            fields.append(item)
        if tag == 0x44:  # Date: days since the epoch; the HTTP API gives its ISO string
            return (_EPOCH + dt.timedelta(days=fields[0])).isoformat(), i
        return (tag, fields), i
    fixed = {0xC0: (None, 0), 0xC2: (False, 0), 0xC3: (True, 0)}
    if m in fixed:
        return fixed[m][0], i
    ints = {0xC8: (">b", 1), 0xC9: (">h", 2), 0xCA: (">i", 4), 0xCB: (">q", 8), 0xC1: (">d", 8)}
    fmt, width = ints[m]
    return struct.unpack(fmt, buf[i : i + width])[0], i + width


class Bolt:
    """A Bolt 5.x (or 4.4) session that logs in, runs statements and pulls every record."""

    SUCCESS, RECORD, FAILURE = 0x70, 0x71, 0x7F

    def __init__(self, port: int, user: str, password: str) -> None:
        self.sock = socket.create_connection((LOOPBACK, port), timeout=60)
        # 5.4 down to 5.0, then 4.4
        self.sock.sendall(b"\x60\x60\xb0\x17" + bytes([0, 4, 4, 5, 0, 0, 4, 4]) + bytes(8))
        agreed = self._read(4)
        self.version = (agreed[3], agreed[2])
        assert self.version >= (4, 4), f"no Bolt version agreed: {agreed!r}"
        auth = {"scheme": "basic", "principal": user, "credentials": password}
        hello: dict[str, Any] = {"user_agent": "barid-test/1"}
        if self.version >= (5, 3):
            hello["bolt_agent"] = {"product": "barid-test/1"}
        if self.version >= (5, 1):
            self._expect(self._ask(0x01, hello))
            self._expect(self._ask(0x6A, auth))
        else:
            self._expect(self._ask(0x01, hello | auth))

    def run(
        self, statement: str, params: dict[str, Any] | None = None, tx_timeout_ms: int | None = None
    ) -> list[dict[str, Any]]:
        extra = {} if tx_timeout_ms is None else {"tx_timeout": tx_timeout_ms}
        fields = self._expect(self._ask(0x10, statement, params or {}, extra))["fields"]
        self._send(0x3F, {"n": -1})
        rows: list[dict[str, Any]] = []
        while True:
            tag, body = self._receive()
            if tag == self.RECORD:
                rows.append(dict(zip(fields, body[0], strict=True)))
                continue
            self._expect((tag, body))
            return rows

    def close(self) -> None:
        try:
            self._send(0x02)
        finally:
            self.sock.close()

    def _ask(self, tag: int, *fields: Any) -> tuple[int, list[Any]]:
        self._send(tag, *fields)
        return self._receive()

    def _expect(self, reply: tuple[int, list[Any]]) -> dict[str, Any]:
        tag, body = reply
        if tag != self.SUCCESS:
            detail = body[0] if body else {}
            self._send(0x0F)  # RESET, so the session can go on
            self._receive()
            raise QueryError(0, str(detail.get("code", tag)), str(detail.get("message", "")))
        return body[0] if body else {}

    def _send(self, tag: int, *fields: Any) -> None:
        message = bytes([0xB0 + len(fields), tag]) + b"".join(_pack(f) for f in fields)
        chunks = b"".join(
            struct.pack(">H", len(message[i : i + 0xFFFF])) + message[i : i + 0xFFFF]
            for i in range(0, len(message), 0xFFFF)
        )
        self.sock.sendall(chunks + b"\x00\x00")

    def _receive(self) -> tuple[int, list[Any]]:
        message = b""
        while True:
            size = struct.unpack(">H", self._read(2))[0]
            if size == 0:
                if message:
                    break
                continue  # a NOOP chunk between messages
            message += self._read(size)
        (tag, fields), _ = _unpack(message, 0)
        return tag, fields

    def _read(self, n: int) -> bytes:
        data = b""
        while len(data) < n:
            part = self.sock.recv(n - len(data))
            if not part:
                msg = "the server closed the connection"
                raise ConnectionError(msg)
            data += part
        return data


def test_the_bolt_client_round_trips_packstream() -> None:
    values: list[Any] = [
        None,
        True,
        -17,
        300,
        -70000,
        2**40,
        1.5,
        "ok",
        "x" * 300,
        [1, [2]],
        {"a": {"b": None}},
    ]
    for value in values:
        assert _unpack(_pack(value), 0)[0] == value


# --- The served store -----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def served() -> Iterator[Serving]:
    serving = Serving(PORTFOLIO, http_port=_free_port(), bolt_port=_free_port(), timeout_s=1, ceiling_s=2)
    with Server(serving, log=subprocess.DEVNULL) as running:
        yield running


def test_it_listens_on_loopback_read_only_safe_and_timed(served: Serving) -> None:
    argv = served.argv()
    assert argv[argv.index("--host") + 1] == LOOPBACK
    assert "--read-only" in argv and "--safe" in argv and not served.live
    assert argv[argv.index("--query-timeout-secs") + 1] == "1"
    assert argv[argv.index("--query-timeout-max-secs") + 1] == "2"
    assert served.password and served.password not in " ".join(argv)  # in its environment only
    with urllib.request.urlopen(f"{served.http}/", timeout=5) as response:  # noqa: S310
        discovery = json.loads(response.read())
    assert discovery["bolt_direct"] == served.bolt == f"bolt://{LOOPBACK}:{served.bolt_port}"


def test_a_catalogue_query_over_http_is_the_in_process_answer(served: Serving) -> None:
    entry = CATALOG.get("portfolio_rule_waste")
    params = {"limit": 500}
    rows = query(served, entry.statement, params)
    assert rows and rows == _in_process(PORTFOLIO, entry.statement, params)


def test_a_catalogue_query_over_bolt_is_the_in_process_answer(served: Serving) -> None:
    entry = CATALOG.get("portfolio_repeat_causes")
    params = {"min_sites": 2, "limit": 100}
    assert served.user and served.password and served.bolt_port
    session = Bolt(served.bolt_port, served.user, served.password)
    try:
        rows = session.run(entry.statement, params)
    finally:
        session.close()
    assert rows and rows == _in_process(PORTFOLIO, entry.statement, params)


def test_dates_come_back_as_iso_strings_on_both_surfaces(served: Serving) -> None:
    statement = "MATCH (m:Month {id: '2025-03'}) RETURN m.first_day AS day LIMIT 1"
    assert query(served, statement) == [{"day": "2025-03-01"}]
    assert served.user and served.password and served.bolt_port
    session = Bolt(served.bolt_port, served.user, served.password)
    try:
        assert session.run(statement) == [{"day": "2025-03-01"}]
    finally:
        session.close()


def test_a_write_is_refused(served: Serving) -> None:
    with pytest.raises(QueryError) as refused:
        query(served, "MERGE (c:Cause {id: 'written'}) RETURN c.id AS id")
    assert refused.value.code == "42N18"
    assert _in_process(PORTFOLIO, "MATCH (c:Cause {id: 'written'}) RETURN count(c) AS n", {}) == [{"n": 0}]


def test_an_unbounded_read_is_refused(served: Serving) -> None:
    with pytest.raises(QueryError, match="SafeModeViolation"):
        query(served, "MATCH (n) RETURN n.id AS id")


def test_a_statement_stops_at_its_budget_and_no_request_raises_the_ceiling(served: Serving) -> None:
    started = time.monotonic()
    with pytest.raises(QueryError) as default:
        query(served, SLOW)
    assert default.value.status == 408 and time.monotonic() - started < 1.9
    started = time.monotonic()
    with pytest.raises(QueryError) as capped:
        query(served, SLOW, timeout_s=60)
    assert capped.value.status == 408 and "after 2s" in capped.value.message
    assert time.monotonic() - started < 4


def test_bolt_has_the_same_budget(served: Serving) -> None:
    assert served.user and served.password and served.bolt_port
    session = Bolt(served.bolt_port, served.user, served.password)
    try:
        started = time.monotonic()
        with pytest.raises(QueryError, match="timed out"):
            session.run(SLOW, tx_timeout_ms=60_000)
        assert time.monotonic() - started < 4
        assert session.run("RETURN 1 AS one") == [{"one": 1}]  # the session goes on
    finally:
        session.close()


def test_a_wrong_password_is_refused(served: Serving) -> None:
    with pytest.raises(QueryError) as refused:
        wrong = Serving(PORTFOLIO, http_port=served.http_port, password=f"not-{served.password}")
        query(wrong, "RETURN 1 AS one")
    assert refused.value.status == 401


def test_the_server_stops_and_frees_its_ports() -> None:
    serving = Serving(PORTFOLIO, http_port=_free_port(), bolt_port=_free_port())
    server = Server(serving, log=subprocess.DEVNULL)
    server.start()
    assert query(serving, "RETURN 1 AS one") == [{"one": 1}]
    assert server.stop() is not None
    assert _closed(serving.http_port) and serving.bolt_port and _closed(serving.bolt_port)


def test_a_folder_store_is_followed_live(tmp_path: Path) -> None:
    """The live twin's store is a folder one writer holds; readers see each commit as it lands."""
    folder = clone(PORTFOLIO, tmp_path / "portfolio")
    serving = Serving(folder, http_port=_free_port(), bolt_port=None)
    assert serving.live and "--read-only=live" in serving.argv()
    count = "MATCH (c:Cause {id: 'arrived'}) RETURN count(c) AS n"
    with Server(serving, log=subprocess.DEVNULL):
        assert query(serving, count) == [{"n": 0}]
        writer = relate.connect(str(folder))
        try:
            writer.execute("MERGE (:Cause:Addressable {id: 'arrived'})").consume()
        finally:
            writer.close()
        deadline = time.monotonic() + 10
        while query(serving, count) != [{"n": 1}]:
            assert time.monotonic() < deadline, "the commit never reached the served store"
            time.sleep(0.05)


def test_the_command_prints_its_urls_and_stops_on_ctrl_c() -> None:
    http, bolt = _free_port(), _free_port()
    command = ["stores", "serve", "qa-doh-portfolio", "--http", str(http), "--bolt", str(bolt)]
    process = subprocess.Popen(
        [sys.executable, "-c", "from barid.cli import app; app()", *command],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env={**os.environ, "COLUMNS": "400"},
    )
    try:
        lines: list[str] = []
        assert process.stdout is not None
        while not any(line.strip().startswith("try") for line in lines):
            line = process.stdout.readline()
            assert line, "".join(lines)
            lines.append(line)
        printed = "".join(lines)
        assert f"POST http://127.0.0.1:{http}/db/neo4j/query/v2" in printed
        assert f"bolt://127.0.0.1:{bolt}" in printed
        password = next(line.split()[-1] for line in lines if line.strip().startswith("password"))
        serving = Serving(PORTFOLIO, http_port=http, bolt_port=bolt, password=password)
        assert query(serving, "MATCH (s:Site) RETURN count(s) AS n") == [{"n": 2}]
        process.send_signal(signal.SIGINT)
        assert process.wait(timeout=20) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
    assert _closed(http) and _closed(bolt)


def test_an_unknown_store_is_named() -> None:
    with pytest.raises(FileNotFoundError, match="no store at"):
        resolve_store("no-such-store", REPO)
    assert resolve_store("qa-doh-portfolio", REPO) == PORTFOLIO.resolve()
