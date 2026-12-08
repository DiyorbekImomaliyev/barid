"""Store I/O: opening Relate stores, batched writes, and packaging.

Conventions (see docs/decisions.md#adr-0003-the-store-layout-depends-on-the-stage):

* Working stores are Parquet folders under ``stores/work/<id>/``; one writer per store.
* Distribution bundles are compacted ``.rl`` files under ``stores/<id>.rl``, produced by
  ``relate clone``. They are what the repository commits and what judges open.
* The browser receives JSONL exports, because the WASM build cannot open ``.rl`` files.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from collections.abc import Generator, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

import relate

from barid.obs import TIMED_OUT, QueryTrace, emit, params_digest
from barid.schema import Label, Rel, apply_schema

if TYPE_CHECKING:
    from barid.catalog import Query

__all__ = [
    "BATCH_SIZE",
    "clone",
    "count_rows",
    "intervention_ids",
    "merge_nodes",
    "merge_relationships",
    "open_store",
    "relate_cli",
    "run",
    "transaction",
]

BATCH_SIZE = 5_000
"""Rows per UNWIND batch; stays well under Relate's 256 MiB per-value memory cap."""

Row = Mapping[str, Any]

os.environ.setdefault("DO_NOT_TRACK", "1")


def open_store(path: str | Path, *, read_only: bool = False, schema: bool = True) -> relate.Connection:
    """Open (or create) a Relate store and, for writable stores, apply the Barid schema."""
    target = str(path)
    if target != ":memory:" and not read_only:
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    db = relate.connect(target, read_only=read_only)
    if schema and not read_only:
        apply_schema(db)
    return db


@contextmanager
def transaction(db: relate.Connection) -> Generator[relate.Connection]:
    """Run a block in one transaction: commit on success, roll back on any error."""
    previous = db.autocommit
    db.autocommit = False
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.autocommit = previous


def _batches(rows: Iterable[Row], size: int) -> Iterator[list[Row]]:
    batch: list[Row] = []
    for row in rows:
        batch.append(row)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def merge_nodes(
    db: relate.Connection,
    label: Label,
    rows: Iterable[Row],
    *,
    extra_labels: Sequence[str] = (),
    batch_size: int = BATCH_SIZE,
) -> int:
    """MERGE nodes on ``id`` and set every other key of each row as a property.

    Each row must contain ``id``. Returns the number of rows written.
    """
    extra = "".join(f":`{name}`" for name in extra_labels)
    set_labels = f", n{extra}" if extra else ""
    statement = f"UNWIND $rows AS r MERGE (n:`{label}` {{id: r.id}}) SET n += r{set_labels}"
    written = 0
    for batch in _batches(rows, batch_size):
        db.execute(statement, {"rows": list(batch)}).consume()
        written += len(batch)
    return written


def merge_relationships(
    db: relate.Connection,
    rel: Rel,
    source: Label,
    target: Label,
    rows: Iterable[Row],
    *,
    batch_size: int = BATCH_SIZE,
) -> int:
    """MERGE relationships between existing nodes matched on ``id``.

    Each row needs ``src`` and ``dst`` ids and may carry ``props`` (a mapping set on the
    relationship). Rows whose endpoints do not exist are skipped by the MATCH.
    Returns the number of rows submitted.
    """
    statement = (
        f"UNWIND $rows AS r "
        f"MATCH (a:`{source}` {{id: r.src}}), (b:`{target}` {{id: r.dst}}) "
        f"MERGE (a)-[e:`{rel}`]->(b) SET e += coalesce(r.props, {{}})"
    )
    written = 0
    for batch in _batches(rows, batch_size):
        db.execute(statement, {"rows": list(batch)}).consume()
        written += len(batch)
    return written


def run(
    db: relate.Connection,
    query: Query,
    params: Mapping[str, Any] | None = None,
    *,
    surface: str = "python",
    timeout_s: float | None = None,
) -> list[Any]:
    """Run one catalogue query and emit its ``QueryTrace`` (rows and wall time, timed out or not).

    ``timeout_s`` sets the connection's statement timeout for this call only. A timeout is traced
    (``timed_out``, and a ``query.timeout`` log event) and then re-raised.
    """
    bound = dict(params or {})
    previous = db.statement_timeout
    if timeout_s is not None:
        db.statement_timeout = timeout_s
    started = time.perf_counter()
    rows: list[Any] = []
    timed_out = False
    try:
        rows = db.execute(query.statement, bound).fetchall()
    except relate.OperationalError as exc:
        timed_out = TIMED_OUT in str(exc)
        raise
    finally:
        if timeout_s is not None:
            db.statement_timeout = previous
        emit(
            QueryTrace(
                query_id=query.id,
                params_digest=params_digest(bound),
                rows=len(rows),
                ms=round((time.perf_counter() - started) * 1000, 3),
                surface=surface,
                timed_out=timed_out,
            )
        )
    return rows


def count_rows(store: str | Path, statement: str) -> int:
    """The ``n`` of a ``... RETURN count(x) AS n`` statement, run on a store opened read-only.

    Post-build hooks report what they wrote this way, after their own writer has closed.
    """
    db = open_store(store, read_only=True)
    try:
        return int(db.execute(statement).fetchall()[0]["n"])
    finally:
        db.close()


def intervention_ids(store: str | Path) -> list[str]:
    """The id of every ``Intervention`` in a store opened read-only, in id order."""
    db = open_store(store, read_only=True)
    try:
        rows = db.execute(f"MATCH (i:{Label.INTERVENTION}) RETURN i.id AS id ORDER BY id").fetchall()
        return [str(row["id"]) for row in rows]
    finally:
        db.close()


def relate_cli() -> str:
    """Path to the ``relate`` CLI (``RELATE_BIN`` overrides PATH lookup)."""
    found = os.environ.get("RELATE_BIN") or shutil.which("relate")
    if not found:
        msg = "relate CLI not found; install it (see README) or set RELATE_BIN"
        raise FileNotFoundError(msg)
    return found


def clone(source: str | Path, destination: str | Path, *, overwrite: bool = False) -> Path:
    """Copy a store to a new layout with ``relate clone`` (e.g. folder -> compacted ``.rl``)."""
    dst = Path(destination)
    if dst.exists():
        if not overwrite:
            msg = f"{dst} exists; pass overwrite=True to replace it"
            raise FileExistsError(msg)
        shutil.rmtree(dst) if dst.is_dir() else dst.unlink()
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(  # noqa: S603 - fixed argv, no shell
        [relate_cli(), "clone", str(source), str(dst)],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "DO_NOT_TRACK": "1"},
    )
    return dst
