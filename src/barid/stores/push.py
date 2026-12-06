"""Push a store to Neo4j Aura with ``relate push``, read it back, and record what ran.

The credentials file (``NEO4J_URI``, ``NEO4J_USERNAME``, ``NEO4J_PASSWORD``; ``.env.aura`` in the
checkout's root, which git ignores) goes to Relate by path only. Barid checks with ``stat`` that it
is a file no one but its owner can read, and never opens it. Everything Relate prints is redacted
(addresses, host and user names) before Barid shows or records it.

1. **A push copy.** The bundle is cloned to a scratch folder and its graph type cut down to the
   keys push merges on. Relate 1.4.0's push stops on a store whose graph type declares relationship
   endpoints (``a SHOW CONSTRAINTS row is missing list column "properties"``); the copy's
   fingerprint is checked equal to the bundle's, so what is pushed is the bundle.
2. **The push.** ``relate push --json`` merges each node on its ``Addressable`` id and each
   relationship on its two ends; nothing is deleted, and a second push updates in place. A
   connection error (an instance paused, or still resuming) is retried after each of ``waits``.
3. **The read-back.** ``relate pull`` (read-only) copies every pushed id back through the same
   credentials; its counts by label and type, and its fingerprint, must equal the bundle's.
4. **The record.** ``reports/portfolio/push.json`` and ``push.md``: what was pushed, when, with which
   Relate, and whether Aura or the local fallback ran (``ran``). No address, host or user name.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import stat
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import relate

from barid import __version__
from barid.paths import bundle_path, write_report
from barid.store import clone, relate_cli
from barid.stores.portfolio import PORTFOLIO_ID, contents, fingerprint

__all__ = [
    "CONSOLE",
    "WAITS_S",
    "ConsoleQuery",
    "PushRun",
    "check_credentials",
    "console_markdown",
    "push_store",
    "redact",
]

WAITS_S = (120.0, 240.0, 240.0)
"""Waits before each retry after a connection error: three retries over about ten minutes."""
RECORD = Path("reports") / "portfolio" / "push.json"
_PUSH_S, _PULL_S = 600, 600


class UnreachableError(RuntimeError):
    """The remote could not be reached (connection refused, no answer, an instance paused)."""


# --- Credentials and redaction --------------------------------------------------------------------


def check_credentials(path: Path) -> None:
    """A regular file only its owner can read; checked with ``stat``, never opened."""
    try:
        info = path.stat()
    except FileNotFoundError:
        msg = f"no file {path.name}"
        raise FileNotFoundError(msg) from None
    if not stat.S_ISREG(info.st_mode):
        msg = f"{path.name} is not a file"
        raise ValueError(msg)
    if info.st_mode & 0o077:
        msg = f"{path.name} can be read by others (mode {stat.S_IMODE(info.st_mode):o}); `chmod 600` it first"
        raise PermissionError(msg)


_REDACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s()'\",]+", re.IGNORECASE), "<address>"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"), "<address>"),
    (re.compile(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d+)?\b", re.IGNORECASE), "<host>"),
    (
        re.compile(r"\b(user(?:name)?|principal)\b(\s*[=:]?\s*)['\"]?[^\s'\",)]+", re.IGNORECASE),
        r"\1\2<user>",
    ),
)


def redact(text: str) -> str:
    """``text`` without addresses, host names, user names or the home folder."""
    text = text.replace(str(Path.home()), "~")
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text.strip()


# --- Running Relate -------------------------------------------------------------------------------


def _relate(args: Sequence[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        [relate_cli(), *args],
        capture_output=True,
        text=True,
        timeout=timeout_s,
        env={**os.environ, "DO_NOT_TRACK": "1", "RELATE_AGENT_MODE": "0"},
        check=False,
    )


_UNREACHABLE = re.compile(
    r"reached no Query API origin|connection refused|connection reset|timed out|timeout|dns|"
    r"lookup|unreachable|os error|HTTP 50[234]|service unavailable",
    re.IGNORECASE,
)


def _fail(what: str, done: subprocess.CompletedProcess[str]) -> RuntimeError:
    message = redact(done.stderr or done.stdout or f"exit {done.returncode}")
    error = UnreachableError if _UNREACHABLE.search(done.stderr or "") else RuntimeError
    return error(f"{what}: {message.removeprefix('Error: ')}")


def relate_cli_version() -> str:
    done = _relate(["--version", "--json"], 30)
    return str(json.loads(done.stdout)["version"]) if done.returncode == 0 else "unknown"


def push_copy(bundle: Path, folder: Path) -> Path:
    """``bundle`` cloned to ``folder`` with a graph type of its id keys only; checked equal."""
    clone(bundle, folder)
    db = relate.connect(str(folder))
    try:
        labels = [
            str(r["label"])
            for r in db.execute("MATCH (n) UNWIND labels(n) AS label RETURN DISTINCT label ORDER BY label")
        ]
        keys = ",\n  ".join(f"(n{i}:{label} => {{id :: STRING IS KEY}})" for i, label in enumerate(labels))
        db.execute(f"ALTER CURRENT GRAPH TYPE SET {{\n  {keys}\n}}").consume()
        copied = fingerprint(db)
    finally:
        db.close()
    original = relate.connect(str(bundle), read_only=True)
    try:
        if copied != fingerprint(original):
            msg = "the push copy differs from the bundle"
            raise RuntimeError(msg)
    finally:
        original.close()
    return folder


def _report(stdout: str) -> dict[str, Any]:
    """The push report, keeping only counts: entity names are labels and types, nothing else."""
    raw = json.loads(stdout)
    entities: list[dict[str, Any]] = []
    for e in raw.get("entities", []):
        name = str(e["entity"])
        if e.get("kind") == "node" and name.startswith("Addressable:"):
            name = name.removeprefix("Addressable:")
        elif e.get("kind") != "node":
            name = name.split("[:", 1)[1].split("]", 1)[0]
        skipped = sum(int(v) for v in (e.get("skipped") or {}).values())
        entities.append(
            {
                "entity": name,
                "kind": "node" if e.get("kind") == "node" else "relationship",
                "total": int(e["total"]),
                "created": int(e["created"]),
                "updated": int(e["updated"]),
                "skipped": skipped,
            }
        )
    return {
        "entities": sorted(entities, key=lambda e: (e["kind"], e["entity"])),
        "rows": int(raw.get("rowsSent", 0)),
        "statements": int(raw.get("statementsSent", 0)),
        "seconds": round(int(raw.get("elapsedMs", 0)) / 1000, 2),
    }


def _push(credentials: Path, copy: Path) -> dict[str, Any]:
    done = _relate(["push", "--to", str(credentials), "--database", str(copy), "--json"], _PUSH_S)
    if done.returncode != 0:
        raise _fail("push", done)
    return _report(done.stdout)


def _push_retrying(
    credentials: Path,
    copy: Path,
    *,
    waits: Sequence[float],
    attempts: list[dict[str, Any]],
    sleep: Callable[[float], None],
    say: Callable[[str], None],
) -> dict[str, Any]:
    """Push, and after a connection error wait and try again, once per wait; log each attempt."""
    for attempt, wait in enumerate([0.0, *waits], start=1):
        if wait:
            say(f"waiting {wait:g} s before attempt {attempt}")
            sleep(wait)
        try:
            pushed = _push(credentials, copy)
        except UnreachableError as error:
            attempts.append({"attempt": attempt, "outcome": str(error)})
            say(f"attempt {attempt}: {error}")
            if attempt > len(waits):
                raise
            continue
        except RuntimeError as error:
            attempts.append({"attempt": attempt, "outcome": str(error)})
            raise
        attempts.append({"attempt": attempt, "outcome": "pushed"})
        return pushed
    msg = "no attempt was made"  # unreachable: the loop runs at least once
    raise AssertionError(msg)


def _read_back(credentials: Path, ids: Sequence[str], folder: Path) -> relate.Connection:
    """Every pushed node, and the relationships between them, pulled read-only into ``folder``."""
    listed = json.dumps(sorted(ids))
    statements = (
        f"MATCH (n) WHERE n.id IN {listed} RETURN n; "
        f"MATCH (a)-[r]->(b) WHERE a.id IN {listed} AND b.id IN {listed} RETURN r"
    )
    done = _relate(
        ["pull", "--from", str(credentials), "--query", statements, "--database", str(folder)], _PULL_S
    )
    if done.returncode != 0:
        raise _fail("read-back", done)
    return relate.connect(str(folder), read_only=True)


# --- The run --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PushRun:
    """What one run did: ``ran`` is ``aura`` (pushed and read back equal) or ``local``."""

    record: dict[str, Any]

    @property
    def ran(self) -> str:
        return str(self.record["ran"])


def push_store(
    credentials: Path,
    *,
    root: Path,
    store_id: str = PORTFOLIO_ID,
    waits: Sequence[float] = WAITS_S,
    record: Path | None = None,
    sleep: Callable[[float], None] = time.sleep,
    say: Callable[[str], None] = lambda _: None,
) -> PushRun:
    """Push ``stores/<store_id>.rl`` to the remote ``credentials`` names, read it back, record it.

    Returns the run; ``ran`` is ``local`` whenever the push did not land and read back equal (its
    ``reason`` says why), and the caller then serves the same store locally.
    """
    bundle = bundle_path(root, store_id)
    source = relate.connect(str(bundle), read_only=True)
    try:
        local = contents(source)
        local_fingerprint = fingerprint(source)
        ids = [str(r["id"]) for r in source.execute("MATCH (n) WHERE n.id IS NOT NULL RETURN n.id AS id")]
        answers = console_rows(source)
    finally:
        source.close()
    started = dt.datetime.now(dt.UTC)
    attempts: list[dict[str, Any]] = []
    entry: dict[str, Any] = {
        "store": store_id,
        "bundle": f"stores/{bundle.name}",
        "bytes": bundle.stat().st_size,
        "fingerprint": local_fingerprint,
        "nodes": local["nodes"],
        "relationships": local["relationships"],
        "when": started.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "relate_cli": relate_cli_version(),
        "relate_db": relate.__version__,
        "barid": __version__,
        "credentials": f"{credentials.name}, passed to relate push and relate pull by path, never read",
        "attempts": attempts,
    }
    try:
        check_credentials(credentials)
        with tempfile.TemporaryDirectory(prefix="barid-push-") as scratch:
            copy = push_copy(bundle, Path(scratch) / "copy")
            pushed = _push_retrying(credentials, copy, waits=waits, attempts=attempts, sleep=sleep, say=say)
            entry["push"] = pushed
            say(f"pushed {pushed['rows']} rows in {pushed['seconds']} s; reading it back")
            back = _read_back(credentials, ids, Path(scratch) / "back")
            try:
                remote = contents(back)
                remote_fingerprint = fingerprint(back)
                same_answers = console_rows(back) == answers
            finally:
                back.close()
        equal = remote == local and remote_fingerprint == local_fingerprint and same_answers
        entry["read_back"] = {
            "how": "relate pull (read-only) of every pushed id through the same credentials",
            "nodes": remote["nodes"],
            "relationships": remote["relationships"],
            "fingerprint": remote_fingerprint,
            "console_queries_answer_the_same": same_answers,
            "equal": equal,
        }
        if not equal:
            msg = "the read-back differs from the bundle (see read_back)"
            raise RuntimeError(msg)
        entry |= {"ran": "aura", "reason": None}
    except (OSError, RuntimeError, ValueError, relate.Error, subprocess.TimeoutExpired) as error:
        reason = (
            redact(str(error)) if not isinstance(error, FileNotFoundError) else f"no file {credentials.name}"
        )
        entry |= {"ran": "local", "reason": reason, "fallback": f"barid stores serve {store_id}"}
    entry["seconds"] = round((dt.datetime.now(dt.UTC) - started).total_seconds(), 1)
    out = root / RECORD if record is None else record
    write_report(entry, out, record_markdown(entry))
    return PushRun(entry)


# --- What the record and the console say ----------------------------------------------------------


def record_markdown(entry: dict[str, Any]) -> str:
    """The run record for the README: Aura or the local fallback, what was pushed, how it was checked."""
    nodes, rels = entry["nodes"], entry["relationships"]
    lines = [f"# {entry['store']} on Neo4j Aura", ""]
    if entry["ran"] == "aura":
        lines.append("**Ran: Aura.** Pushed with `relate push`, read back with `relate pull`: equal.")
    else:
        lines.append(
            f"**Ran: local.** Aura was not used: {entry['reason']}. The same store is served on this "
            f"machine instead, loopback only (`{entry['fallback']}`)."
        )
    lines += [
        "",
        f"- When: {entry['when']} (UTC), {entry['seconds']} s, attempts: {len(entry['attempts'])}",
        f"- Relate CLI {entry['relate_cli']}, relate-db {entry['relate_db']}, Barid {entry['barid']}",
        f"- Store: `{entry['bundle']}` ({entry['bytes'] / 1e6:.2f} MB), fingerprint `{entry['fingerprint']}`",
        f"- {sum(nodes.values())} nodes, {sum(rels.values())} relationships; nothing below building level",
    ]
    if "push" in entry:
        created = sum(e["created"] for e in entry["push"]["entities"])
        updated = sum(e["updated"] for e in entry["push"]["entities"])
        skipped = sum(e["skipped"] for e in entry["push"]["entities"])
        lines.append(
            f"- Push: {created} created, {updated} updated (there from an earlier push), {skipped} skipped, "
            "nothing deleted"
        )
    if "read_back" in entry:
        back = entry["read_back"]
        verdict = "equal to the store" if back["equal"] else "**different from the store**"
        lines.append(f"- Read back: {back['how']}; counts and fingerprint {verdict}")
    lines += ["", "| Label | Nodes |", "|---|---:|"]
    lines += [f"| {label} | {n} |" for label, n in nodes.items()]
    lines += ["", "| Relationship | Count |", "|---|---:|"]
    lines += [f"| {kind} | {n} |" for kind, n in rels.items()]
    return "\n".join(lines) + "\n"


@dataclass(frozen=True, slots=True)
class ConsoleQuery:
    """A read-only query a reader can paste into the Aura console, and what it answers."""

    title: str
    statement: str


CONSOLE = (
    ConsoleQuery(
        "The two sites side by side, each with the site store that holds its detail",
        """MATCH (s:Site)-[:DETAILED_IN]->(st:SiteStore)
MATCH (b:Building)-[:LOCATED_AT]->(s)
OPTIONAL MATCH (b)-[f:FLAGGED_BY]->(:Rule)
WITH s, st, b, sum(f.open_findings) AS open
RETURN s.id AS site, st.id AS site_store, s.simulated AS simulated, count(b) AS buildings,
       sum(open) AS open_findings
ORDER BY site""",
    ),
    ConsoleQuery(
        "Which rule wastes the most electricity across the sites (open findings priced a year ahead)",
        """MATCH (s:Site)<-[:LOCATED_AT]-(b:Building)-[f:FLAGGED_BY]->(r:Rule)
WHERE f.open_kwh_per_year IS NOT NULL
WITH r, s, sum(f.open_findings) AS open, sum(f.open_kwh_per_year) AS kwh
ORDER BY r.id, s.id
WITH r, collect(s.id) AS sites, sum(open) AS open_findings, sum(kwh) AS kwh
RETURN r.id AS rule, sites, open_findings, round(kwh, 1) AS open_kwh_per_year
ORDER BY open_kwh_per_year DESC, rule
LIMIT 5""",
    ),
    ConsoleQuery(
        "Where the same cause repeats: causes the rules found at more than one site",
        """MATCH (s:Site)<-[:LOCATED_AT]-(:Building)-[f:FLAGGED_BY]->(:Rule)-[:DIAGNOSES]->(c:Cause)
WITH c, s, sum(f.findings) AS findings, sum(f.open_findings) AS open
ORDER BY c.id, s.id
WITH c, collect(s.id) AS sites, sum(findings) AS findings, sum(open) AS open_findings
WHERE size(sites) > 1
RETURN c.id AS cause, sites, findings, open_findings
ORDER BY findings DESC, cause""",
    ),
)
"""Three read-only queries in plain Cypher (Neo4j 5 and Relate alike) on the pushed portfolio."""


def console_rows(db: relate.Connection) -> list[list[dict[str, Any]]]:
    """Each console query's rows on ``db``."""
    return [[dict(r) for r in db.execute(q.statement).fetchall()] for q in CONSOLE]


def console_markdown(rows: Sequence[Sequence[dict[str, Any]]]) -> str:
    """The console queries with the rows they return, for the README."""
    lines = [
        "# Three queries to run in the Aura console",
        "",
        "Read-only, on the pushed portfolio store (simulated data). Paste one at a time into the",
        "Query tab of the instance's console; each returns the rows below.",
    ]
    for n, (q, answer) in enumerate(zip(CONSOLE, rows, strict=True), start=1):
        lines += ["", f"## {n}. {q.title}", "", "```cypher", q.statement, "```", ""]
        if not answer:
            lines.append("(no rows)")
            continue
        fields = list(answer[0])
        lines += ["| " + " | ".join(fields) + " |", "|" + "---|" * len(fields)]
        lines += ["| " + " | ".join(_cell(r[f]) for f in fields) + " |" for r in answer]
    return "\n".join(lines) + "\n"


def _cell(value: Any) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(_cell(v) for v in value) + "]"  # pyright: ignore[reportUnknownVariableType]
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float):
        return f"{value:,.1f}"
    return str(value)


def write_console(root: Path, store_id: str = PORTFOLIO_ID, out: Path | None = None) -> Path:
    """``reports/portfolio/console.md`` from the bundle's own answers."""
    db = relate.connect(str(bundle_path(root, store_id)), read_only=True)
    try:
        rows = console_rows(db)
    finally:
        db.close()
    path = root / RECORD.with_name("console.md") if out is None else out
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(console_markdown(rows))
    return path
