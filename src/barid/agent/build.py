"""Ship the recorded sessions' judgments and the inbox inside the campus stores.

The campus ships as two bundles cut from one simulation (``barid stores build``): the
end-2025 snapshot ``qa-doh-campus-2025``, which the sessions are recorded against, and
``qa-doh-campus``, which carries on to 2026-10-31. Each is the twin, then fault detection,
then M&V, each a post-build hook on the working folder store. The agent has two hooks:
:func:`write_agent_ledger`, then :func:`write_inbox_cards`, which runs last of all because a
card reads the findings, outcomes and judgments every other hook writes.

It replays every packaged session and writes the ledger only of the sessions that verify. A
session is verified against the store it was recorded against: the working store when that is
the store being built, else the recorded bundle. The 2026 campus therefore carries judgments
verified on the snapshot, whose days it shares. A session that does not verify is left out and
counted, and the replay test then fails loudly until it is recorded again. Then the committed
approvals whose work falls within the store's horizon are applied and graded at the times the
file states (:mod:`barid.agent.approvals`), so building a store twice gives the same store.

Replay digests exclude the ledger (:mod:`barid.agent.digest`, :mod:`barid.agent.guard`), so a
bundle that carries these judgments still verifies every session recorded against it before.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import relate

from barid.agent.approvals import apply_approvals, load_approvals
from barid.agent.horizon import store_horizon
from barid.agent.inbox import build_cards
from barid.agent.ledger import clear_agent_ledger, write_judgments
from barid.agent.mcp import McpExecutor
from barid.agent.replay import replay
from barid.agent.session import SessionRecord, load_session
from barid.agent.settings import APPROVALS, QUERIES, REPO_ROOT, SESSIONS
from barid.catalog import Catalog
from barid.paths import BuildContext, bundle_path
from barid.store import open_store

__all__ = ["ledger_from_sessions", "write_agent_ledger", "write_inbox_cards"]


def ledger_from_sessions(
    store: Path,
    sessions: Path,
    *,
    label: str | None = None,
    root: Path = REPO_ROOT,
    approvals: Path | None = APPROVALS,
) -> dict[str, int]:
    """Replace the agent's ledger in the folder ``store`` with that of the sessions that verify.

    ``label`` is ``store`` as a session records it (``stores/<id>.rl``). A session recorded
    against ``label``, or every session when ``label`` is None, is verified against ``store``;
    any other against the bundle it names, under ``root``. Then ``approvals`` are applied.
    """
    records = [load_session(path) for path in sorted(sessions.glob("*.json"))]
    catalog = Catalog.load(QUERIES)
    plan = None if approvals is None else load_approvals(approvals)
    db = open_store(store)
    try:
        verified = asyncio.run(_verified(records, store, db, catalog, label=label, root=root))
        clear_agent_ledger(db)
        judgments = sum(len(write_judgments(db, record)) for record in verified)
        horizon = store_horizon(db, catalog)
        approved = (
            {}
            if plan is None
            else apply_approvals(
                db,
                plan,
                {r.id: r for r in verified},
                horizon=None if horizon is None else horizon.last_day,
            )
        )
        runs = db.execute("MATCH (q:QueryRun) RETURN count(q) AS n").fetchall()[0]["n"]
    finally:
        db.close()
    return {
        "Judgment": judgments,
        "QueryRun": int(runs),
        "agent_sessions": len(verified),
        "agent_sessions_stale": len(records) - len(verified),
    } | approved


async def _verified(
    records: list[SessionRecord],
    store: Path,
    db: relate.Connection,
    catalog: Catalog,
    *,
    label: str | None,
    root: Path,
) -> list[SessionRecord]:
    kept: list[SessionRecord] = []
    for record in records:
        target = store if label is None or record.store == label else root / record.store
        if not target.exists():
            continue
        harness = db if target == store else relate.connect(str(target), read_only=True)
        try:
            async with McpExecutor.open(target, explore=record.explore) as executor:
                result = await replay(record, db=harness, catalog=catalog, executor=executor)
        finally:
            if harness is not db:
                harness.close()
        if result.ok:
            kept.append(record)
    return kept


def write_agent_ledger(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook: the packaged sessions' judgments and approvals, after fault detection and M&V."""
    label = bundle_path(ctx.root, ctx.store_id).relative_to(ctx.root).as_posix()
    return ledger_from_sessions(ctx.work_dir, SESSIONS, label=label, root=ctx.root)


def write_inbox_cards(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook, run last: one inbox card per finding that gets one (:mod:`barid.agent.inbox`).

    A build starts from an empty working store and :func:`build_cards` renders every card from
    the graph alone, so building a store twice writes the same cards.
    """
    db = open_store(ctx.work_dir)
    try:
        cards = build_cards(db, Catalog.load(QUERIES))
    finally:
        db.close()
    return {"InboxItem": len(cards)}
