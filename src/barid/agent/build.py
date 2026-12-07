"""Ship the recorded sessions' judgments and the inbox inside the campus stores.

The campus ships as two bundles cut from one simulation (``barid stores build``): the
end-2025 snapshot ``qa-doh-campus-2025``, which the sessions are recorded against, and
``qa-doh-campus``, which carries on to 2026-10-31. Each is the twin, then fault detection,
then M&V, each a post-build hook on the working folder store. The agent has three hooks:
:func:`write_agent_ledger`, then :func:`write_inbox_cards`, because a card reads the findings,
outcomes and judgments every other hook writes, and :func:`write_search_entries` last of all,
because search reads the cards too.

The hotel has its own ledger hook, :func:`write_hotel_agent_ledger`: only the sessions recorded
against the hotel, and no approvals.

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
import datetime as dt
from pathlib import Path
from typing import Any

import relate

from barid.agent.approvals import apply_approvals, approval_commands, load_approvals
from barid.agent.audit import append, head
from barid.agent.commands import apply
from barid.agent.digest import digest
from barid.agent.horizon import store_horizon
from barid.agent.inbox import build_cards
from barid.agent.ledger import clear_agent_ledger, write_judgments
from barid.agent.mcp import McpExecutor
from barid.agent.replay import replay
from barid.agent.search import write_entries
from barid.agent.session import SessionRecord, load_session
from barid.agent.settings import APPROVALS, QUERIES, REPO_ROOT, SESSIONS
from barid.catalog import Catalog
from barid.paths import BuildContext, bundle_path
from barid.schema import Label, Rel
from barid.store import open_store, transaction

__all__ = [
    "ledger_from_sessions",
    "record_chain",
    "write_agent_ledger",
    "write_hotel_agent_ledger",
    "write_hotel_inbox_cards",
    "write_inbox_cards",
    "write_search_entries",
]


CARD_CALLS = "cards"
"""Where, under the sessions folder, the workflow's recorded card calls live."""


def ledger_from_sessions(
    store: Path,
    sessions: Path,
    *,
    label: str | None = None,
    root: Path = REPO_ROOT,
    approvals: Path | None = APPROVALS,
    own_only: bool = False,
) -> dict[str, int]:
    """Replace the agent's ledger in the folder ``store`` with that of the sessions that verify.

    ``label`` is ``store`` as a session records it (``stores/<id>.rl``). A session recorded
    against ``label``, or every session when ``label`` is None, is verified against ``store``;
    any other against the bundle it names, under ``root``, unless ``own_only`` leaves it out.
    Then ``approvals`` are applied.

    The ambient workflow's recorded card calls (``sessions/cards/``, :mod:`barid.agent.workflow`)
    are sessions too: one that verifies writes the judgment that explains its card.
    """
    paths = [*sorted(sessions.glob("*.json")), *sorted((sessions / CARD_CALLS).glob("*.json"))]
    records = [load_session(path) for path in paths]
    if own_only:
        records = [r for r in records if r.store == label]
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
                result = await replay(record, db=harness, catalog=catalog, executor=executor, store=target)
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


def write_hotel_agent_ledger(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook on the hotel: the judgments of the sessions recorded against the hotel itself.

    A session recorded on the campus is about the campus, so it is left out rather than verified
    elsewhere and written here. No approvals file names a hotel card, so none is applied: the
    hotel's ledger holds no decision or grade that nobody made.
    """
    label = bundle_path(ctx.root, ctx.store_id).relative_to(ctx.root).as_posix()
    return ledger_from_sessions(
        ctx.work_dir, SESSIONS, label=label, root=ctx.root, approvals=None, own_only=True
    )


def write_inbox_cards(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook, run last: the inbox and the hash-chained ledger of what built it.

    One card per finding that gets one (:mod:`barid.agent.inbox`), then :func:`record_chain`. A
    build starts from an empty working store and both are rendered from the graph alone, so
    building a store twice writes the same cards and the same chain.
    """
    return _write_cards(ctx, by_cause=False)


def write_hotel_inbox_cards(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook, run last on a hotel: every finding on a card, guest rooms one card per cause.

    A guest-room rule judges each room alone, so one fault upstream shows as dozens of room
    findings; their card is about the rule, the episode and what the rooms share
    (:mod:`barid.fdd.groups`). Then :func:`record_chain`, as for the campus.
    """
    return _write_cards(ctx, by_cause=True)


def write_search_entries(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook, run after the cards: what search reads (:func:`barid.agent.search.write_entries`)."""
    db = open_store(ctx.work_dir)
    try:
        return write_entries(db)
    finally:
        db.close()


def _write_cards(ctx: BuildContext, *, by_cause: bool) -> dict[str, int]:
    db = open_store(ctx.work_dir)
    try:
        catalog = Catalog.load(QUERIES)
        cards = build_cards(db, catalog, by_cause=by_cause)
        counts = record_chain(db, catalog)
    finally:
        db.close()
    return {"InboxItem": len(cards)} | counts


_JUDGMENTS = f"""
MATCH (j:{Label.JUDGMENT})
RETURN j.id AS id, j.session AS session, j.claim AS claim, toString(j.created_at) AS at
ORDER BY id
LIMIT 10000
"""
_CARDS = f"""
MATCH (c:{Label.INBOX_ITEM})-[:{Rel.RAISED_FOR}]->(f:{Label.FINDING})
RETURN c.id AS id, f.id AS finding, c.rank AS rank, c.text_source AS text_source, toString(c.opened_at) AS at
ORDER BY rank, id
LIMIT 10000
"""
_GRADED = f"""
MATCH (j:{Label.JUDGMENT})
WHERE j.graded_at IS NOT NULL
RETURN j.id AS id, j.outcome AS outcome, j.outcome_verdict AS verdict, toString(j.graded_at) AS at
ORDER BY id
LIMIT 10000
"""


def record_chain(
    db: relate.Connection, catalog: Catalog, approvals: Path | None = APPROVALS
) -> dict[str, int]:
    """Write the store's ledger chain in the fixed order a build applies events.

    First what the sessions and the inbox wrote, in time order (``judgment_written``,
    ``card_created``); then the committed approvals as commands, in file order (``decided``),
    each card M&V verified (``outcome_recorded``) and each judgment graded (``graded``).
    Every time is one the graph or the approvals file states, never the clock, so the chain and
    its head are the same on every rebuild.
    """
    found: list[tuple[dt.datetime, str, str, dict[str, Any]]] = [
        (
            _instant(r["at"]),
            "judgment_written",
            str(r["id"]),
            {"judgment": str(r["id"]), "session": str(r["session"]), "claim": digest(str(r["claim"]))},
        )
        for r in db.execute(_JUDGMENTS).fetchall()
    ]
    found += [
        (
            _instant(r["at"]),
            "card_created",
            str(r["id"]),
            {
                "card": str(r["id"]),
                "finding": str(r["finding"]),
                "rank": int(r["rank"]),
                "text_source": str(r["text_source"]),
            },
        )
        for r in db.execute(_CARDS).fetchall()
    ]
    with transaction(db):
        for at, kind, subject, payload in sorted(found, key=lambda e: (e[0], e[1], e[2])):
            append(db, catalog, kind, subject, at=at, payload=payload)
    decided = verified = 0
    plan = None if approvals is None else load_approvals(approvals)
    if plan is not None:
        records = {r.id: r for r in (load_session(p) for p in sorted(SESSIONS.glob("*.json")))}
        verify_card = catalog.get("card_verify").statement
        for command in approval_commands(db, plan, records):
            apply(db, catalog, command)
            decided += 1
            with transaction(db):
                params = {"card": command.target, "at": plan.graded_at.isoformat()}
                for row in db.execute(verify_card, params).fetchall():
                    payload = {"card": command.target, "outcome": str(row["outcome"]), "verdict": "verified"}
                    append(
                        db,
                        catalog,
                        "outcome_recorded",
                        str(row["outcome"]),
                        at=plan.graded_at,
                        payload=payload,
                    )
                    verified += 1
    with transaction(db):
        for r in db.execute(_GRADED).fetchall():
            payload = {"judgment": str(r["id"]), "outcome": str(r["outcome"]), "verdict": str(r["verdict"])}
            append(db, catalog, "graded", str(r["id"]), at=_instant(r["at"]), payload=payload)
    chain = head(db)
    return {
        "LedgerEvent": 0 if chain is None else chain.seq + 1,
        "Decision": decided,
        "card_verified": verified,
    }


def _instant(text: object) -> dt.datetime:
    """A Relate date-time as text (``...+03:00[Asia/Qatar]``) as an aware datetime."""
    return dt.datetime.fromisoformat(str(text).split("[", 1)[0])
