"""``barid stores push``: the portfolio pushed, read back and recorded, against a local stand-in.

The stand-in for Aura is a writable ``relate serve`` on a scratch folder: the same HTTP Query API
``relate push`` and ``relate pull`` speak to Aura. Nothing here reaches outside 127.0.0.1.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest
import relate

from barid.store import relate_cli
from barid.stores.portfolio import PORTFOLIO_ID, contents
from barid.stores.push import CONSOLE, check_credentials, console_markdown, console_rows, push_store, redact

REPO = Path(__file__).resolve().parents[2]
PORTFOLIO = REPO / "stores" / f"{PORTFOLIO_ID}.rl"
USER, PASSWORD = "stand-in-user", "stand-in-secret"

pytestmark = [
    pytest.mark.skipif(
        shutil.which("relate") is None and "RELATE_BIN" not in os.environ, reason="no relate CLI"
    ),
    pytest.mark.skipif(not PORTFOLIO.exists(), reason="portfolio store not built"),
]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _credentials(path: Path, port: int, password: str = PASSWORD) -> Path:
    path.write_text(f"NEO4J_URI=http://127.0.0.1:{port}\nNEO4J_USERNAME={USER}\nNEO4J_PASSWORD={password}\n")
    path.chmod(0o600)
    return path


@pytest.fixture
def stand_in(tmp_path: Path) -> Iterator[tuple[int, Path]]:
    """A writable ``relate serve`` on an empty folder store: the remote a push lands in."""
    port, target = _free_port(), tmp_path / "remote"
    process = subprocess.Popen(
        [relate_cli(), "serve", "--database", str(target), "--http", str(port)],
        env={**os.environ, "DO_NOT_TRACK": "1", "RELATE_AUTH": f"{USER}:{PASSWORD}"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1):
                    break
            except (urllib.error.URLError, ConnectionError):
                assert time.monotonic() < deadline, "the stand-in never answered"
                time.sleep(0.1)
        yield port, target
    finally:
        process.terminate()
        process.wait(timeout=10)


def _record_text(tmp_path: Path) -> str:
    return (tmp_path / "push.json").read_text() + (tmp_path / "push.md").read_text()


def _no_secrets(text: str) -> None:
    for secret in ("127.0.0.1", USER, PASSWORD, str(Path.home())):
        assert secret not in text


def test_a_push_lands_reads_back_equal_and_is_recorded(stand_in: tuple[int, Path], tmp_path: Path) -> None:
    port, _ = stand_in
    creds = _credentials(tmp_path / "aura.env", port)
    run = push_store(creds, root=REPO, waits=(), record=tmp_path / "push.json")
    assert run.ran == "aura", run.record.get("reason")
    record = run.record
    db = relate.connect(str(PORTFOLIO), read_only=True)
    try:
        local = contents(db)
    finally:
        db.close()
    assert record["read_back"]["equal"] and record["read_back"]["console_queries_answer_the_same"]
    assert record["read_back"]["nodes"] == local["nodes"] == record["nodes"]
    assert record["read_back"]["fingerprint"] == record["fingerprint"]
    assert sum(e["created"] for e in record["push"]["entities"]) == sum(local["nodes"].values()) + sum(
        local["relationships"].values()
    )
    assert record["credentials"].startswith("aura.env,")
    assert "Ran: Aura" in (tmp_path / "push.md").read_text()
    _no_secrets(_record_text(tmp_path))


def test_a_second_push_updates_in_place(stand_in: tuple[int, Path], tmp_path: Path) -> None:
    port, _ = stand_in
    creds = _credentials(tmp_path / "aura.env", port)
    push_store(creds, root=REPO, waits=(), record=tmp_path / "first.json")
    again = push_store(creds, root=REPO, waits=(), record=tmp_path / "push.json")
    entities = again.record["push"]["entities"]
    assert again.ran == "aura" and sum(e["created"] for e in entities) == 0
    assert sum(e["updated"] for e in entities) == sum(e["total"] for e in entities)
    assert again.record["read_back"]["nodes"] == again.record["nodes"]  # nothing doubled


def test_an_unreachable_remote_is_retried_then_falls_back_to_local(tmp_path: Path) -> None:
    creds = _credentials(tmp_path / "aura.env", _free_port())
    waited: list[float] = []
    run = push_store(
        creds, root=REPO, waits=(1.0, 2.0, 3.0), record=tmp_path / "push.json", sleep=waited.append
    )
    assert run.ran == "local" and waited == [1.0, 2.0, 3.0]
    assert len(run.record["attempts"]) == 4 and "push" not in run.record
    assert "reached no Query API origin" in run.record["reason"]
    assert run.record["fallback"] == f"barid stores serve {PORTFOLIO_ID}"
    assert "Ran: local" in (tmp_path / "push.md").read_text()
    _no_secrets(_record_text(tmp_path))


def test_a_refused_login_is_not_retried(stand_in: tuple[int, Path], tmp_path: Path) -> None:
    port, _ = stand_in
    creds = _credentials(tmp_path / "aura.env", port, password="not-the-password")  # noqa: S106
    run = push_store(creds, root=REPO, waits=(1.0,), record=tmp_path / "push.json", sleep=pytest.fail)
    assert run.ran == "local" and len(run.record["attempts"]) == 1
    assert "authentication" in run.record["reason"]
    _no_secrets(_record_text(tmp_path))


def test_credentials_others_can_read_are_refused_before_anything_runs(tmp_path: Path) -> None:
    creds = _credentials(tmp_path / "aura.env", _free_port())
    creds.chmod(0o644)
    run = push_store(creds, root=REPO, waits=(), record=tmp_path / "push.json", sleep=pytest.fail)
    assert run.ran == "local" and "chmod 600" in run.record["reason"] and run.record["attempts"] == []
    missing = push_store(tmp_path / "none.env", root=REPO, waits=(), record=tmp_path / "push.json")
    assert missing.ran == "local" and missing.record["reason"] == "no file none.env"


def test_the_credentials_check_never_opens_the_file(tmp_path: Path) -> None:
    creds = _credentials(tmp_path / "aura.env", _free_port())
    creds.chmod(0o200)  # not even its owner can read it: a check that opened it would fail
    check_credentials(creds)


def test_redaction_removes_addresses_hosts_and_users() -> None:
    message = (
        "Error: push failed: pre-read failed: NEO4J_URI reached no Query API origin (tried "
        "https://abcd1234.databases.neo4j.io/db/neo4j/query/v2 (io: dns error)); "
        "host abcd1234.databases.neo4j.io:7687, "
        "10.1.2.3:443, user=neo4j, username: 'someone'"
    )
    clean = redact(message)
    for leak in ("abcd1234", "databases.neo4j.io", "10.1.2.3", "neo4j,", "someone"):
        assert leak not in clean
    assert "reached no Query API origin" in clean


def test_the_console_queries_answer_from_the_store() -> None:
    db = relate.connect(str(PORTFOLIO), read_only=True)
    try:
        sites, rules, causes = console_rows(db)
    finally:
        db.close()
    assert [r["site_store"] for r in sites] == ["qa-doh-campus", "qa-doh-hotel"]
    assert all(r["simulated"] is True for r in sites)
    kwh = [r["open_kwh_per_year"] for r in rules]
    assert 0 < len(rules) <= 5 and kwh == sorted(kwh, reverse=True)
    assert causes and all(len(r["sites"]) > 1 for r in causes)
    text = console_markdown([sites, rules, causes])
    assert text.count("```cypher") == len(CONSOLE) == 3
    assert sites[0]["site"] in text
