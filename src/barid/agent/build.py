"""Ship the recorded sessions' judgments inside the campus store.

The campus bundle is a build product (``barid stores build qa-doh-campus``): the twin, then
fault detection, then M&V, each a post-build hook on the working folder store.
:func:`write_agent_ledger` is the agent's hook, run last. It replays every packaged session
against the working store and writes the ledger only of the sessions that verify, so the
bundle's judgments always match the graph they are about. A session that no longer verifies
is left out and counted, and the replay test then fails loudly until it is recorded again.

Replay digests exclude the ledger (:mod:`barid.agent.digest`, :mod:`barid.agent.guard`), so a
bundle that carries these judgments still verifies every session recorded against it before.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import relate

from barid.agent.ledger import clear_agent_ledger, write_judgments
from barid.agent.mcp import McpExecutor
from barid.agent.replay import replay
from barid.agent.session import SessionRecord, load_session
from barid.agent.settings import QUERIES, SESSIONS
from barid.catalog import Catalog
from barid.store import open_store
from barid.stores.registry import BuildContext

__all__ = ["ledger_from_sessions", "write_agent_ledger"]


def ledger_from_sessions(store: Path, sessions: Path) -> dict[str, int]:
    """Replace the agent's ledger in the folder ``store`` with that of the sessions that replay cleanly."""
    records = [load_session(path) for path in sorted(sessions.glob("*.json"))]
    catalog = Catalog.load(QUERIES)
    db = open_store(store)
    try:
        verified = asyncio.run(_verified(records, store, db, catalog))
        clear_agent_ledger(db)
        judgments = sum(len(write_judgments(db, record)) for record in verified)
        runs = db.execute("MATCH (q:QueryRun) RETURN count(q) AS n").fetchall()[0]["n"]
    finally:
        db.close()
    return {
        "Judgment": judgments,
        "QueryRun": int(runs),
        "agent_sessions": len(verified),
        "agent_sessions_stale": len(records) - len(verified),
    }


async def _verified(
    records: list[SessionRecord], store: Path, db: relate.Connection, catalog: Catalog
) -> list[SessionRecord]:
    kept: list[SessionRecord] = []
    for record in records:
        async with McpExecutor.open(store, explore=record.explore) as executor:
            result = await replay(record, db=db, catalog=catalog, executor=executor)
        if result.ok:
            kept.append(record)
    return kept


def write_agent_ledger(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook: the packaged sessions' judgments, after fault detection and M&V."""
    return ledger_from_sessions(ctx.work_dir, SESSIONS)
