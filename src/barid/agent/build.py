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

A store carries the sessions of its own site whose day of data it reaches
(:func:`barid.agent.session.carried_by`). It replays each and writes the ledger only of those
that verify. A session recorded against another store, such as the snapshot's sessions in the
2026 campus, is verified on that store's bundle. A session recorded against the store being built
is verified on a copy of the working store brought to what the session saw: the carried sessions'
judgments and approvals, the cards, the people's commands and the search entries
(:func:`_verify_on_a_copy`). At this hook the working store has none of those yet, so a session
that searched or read a card's memory would not verify on it, in a fresh build or any other. A
session that does not verify is left out and counted, and the replay test then fails loudly until
it is recorded again. Then the committed approvals whose work falls within the store's horizon are
applied and graded at the times the file states (:mod:`barid.agent.approvals`).

Every time a build stamps is the store's own (:func:`barid.agent.horizon.store_instant`, the
midnight after its last day) or one the approvals file states, never the clock, so building a
store twice gives the same store. Replay compares what the ledger does not move: digests exclude
the agent's judgments (:mod:`barid.agent.guard`), a card's memory is compared with its ledger
events masked, and a search by the building things it found (:mod:`barid.agent.replay`).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import relate

from barid.agent.approvals import Approvals, apply_approvals, approval_commands, load_approvals
from barid.agent.audit import append, head
from barid.agent.commands import apply
from barid.agent.digest import digest
from barid.agent.horizon import store_horizon, store_instant
from barid.agent.inbox import build_cards
from barid.agent.ledger import clear_agent_ledger, write_judgments
from barid.agent.mcp import McpExecutor
from barid.agent.memory import refresh
from barid.agent.replay import replay
from barid.agent.search import write_entries
from barid.agent.session import SessionRecord, carried_by, load_session
from barid.agent.settings import APPROVALS, QUERIES, REPO_ROOT, SESSIONS
from barid.catalog import Catalog
from barid.obs import log
from barid.paths import BuildContext, bundle_path
from barid.schema import Label, Rel
from barid.store import clone, open_store, transaction

__all__ = [
    "carried",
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
    by_cause: bool = False,
    previews: Callable[[Path], object] | None = None,
) -> dict[str, int]:
    """Replace the agent's ledger in the folder ``store`` with that of the sessions that verify.

    ``previews`` writes the twin's previews into a folder store; the composition layer hands it in
    (the agent never imports the simulator), so the verification copy holds the previews a session
    read through ``whatif_preview``, as the store it was recorded on did.

    ``label`` is ``store`` as a session records it (``stores/<id>.rl``). The store carries the
    sessions of its site that its data reaches (:func:`carried_by`); ``own_only`` keeps only those
    recorded against ``label``. A session recorded against ``label``, or every session when
    ``label`` is None, is verified on a copy of ``store`` brought to what the session saw (its
    cards built ``by_cause`` as the store's inbox hook builds them); any other on the bundle it
    names, under ``root``. Then ``approvals`` are applied.

    The ambient workflow's recorded card calls (``sessions/cards/``, :mod:`barid.agent.workflow`)
    are sessions too: one that verifies writes the judgment that explains its card.
    """
    catalog = Catalog.load(QUERIES)
    plan = None if approvals is None else load_approvals(approvals)
    db = relate.connect(str(store), read_only=True)
    try:
        horizon = store_horizon(db, catalog)
        records = carried(db, catalog, _records(sessions))
    finally:
        db.close()
    if own_only:
        records = [r for r in records if r.store == label]
    own = [r for r in records if label is None or r.store == label]
    elsewhere = [r for r in records if r not in own]
    ok = {r.id for r in asyncio.run(_verified(elsewhere, lambda r: root / r.store, catalog))}
    ok |= _verify_on_a_copy(
        store,
        own,
        [r for r in elsewhere if r.id in ok],
        sessions,
        plan=plan,
        approvals=approvals,
        by_cause=by_cause,
        catalog=catalog,
        previews=previews,
    )
    verified = [r for r in records if r.id in ok]
    db = open_store(store)
    try:
        clear_agent_ledger(db)
        judgments = sum(len(write_judgments(db, record)) for record in verified)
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


def _records(sessions: Path) -> list[SessionRecord]:
    paths = [*sorted(sessions.glob("*.json")), *sorted((sessions / CARD_CALLS).glob("*.json"))]
    return [load_session(path) for path in paths]


_SITES = "MATCH (s:Site) RETURN s.id AS id ORDER BY id LIMIT 100"


def carried(db: relate.Connection, catalog: Catalog, records: Sequence[SessionRecord]) -> list[SessionRecord]:
    """The ``records`` the store on ``db`` carries: of a site it holds, as of a day its data reaches."""
    sites = {str(r["id"]) for r in db.execute(_SITES).fetchall()}
    horizon = store_horizon(db, catalog)
    last_day = None if horizon is None else horizon.last_day
    return [r for r in records if carried_by(r, sites=sites, last_day=last_day)]


def _verify_on_a_copy(
    store: Path,
    own: Sequence[SessionRecord],
    others: Sequence[SessionRecord],
    sessions: Path,
    *,
    plan: Approvals | None,
    approvals: Path | None,
    by_cause: bool,
    catalog: Catalog,
    previews: Callable[[Path], object] | None = None,
) -> set[str]:
    """The ids of the ``own`` sessions that verify on a copy of ``store`` as they saw it.

    The copy gets what the inbox, preview and search hooks add after this one: every carried
    session's judgments (``own`` and the ``others`` that verified), the approvals, the cards and the
    chain with the people's commands, the twin's previews (with ``previews``), and the search
    entries. What the ledger grows by since a session was recorded is what replay does not compare
    (see the module docstring).
    """
    if not own:
        return set()
    with tempfile.TemporaryDirectory(prefix="verify-", dir=store.parent) as scratch:
        copy = clone(store, Path(scratch) / "store")
        db = open_store(copy)
        try:
            clear_agent_ledger(db)
            for record in [*own, *others]:
                write_judgments(db, record)
            if plan is not None:
                horizon = store_horizon(db, catalog)
                every = {r.id: r for r in [*own, *others]}
                apply_approvals(db, plan, every, horizon=None if horizon is None else horizon.last_day)
            build_cards(db, catalog, at=store_instant(db, catalog), by_cause=by_cause)
            # The inbox hook applies the people's commands from the approvals file on every store, the
            # hotel's too, though the hotel's ledger hook grades no approval (``approvals`` None).
            record_chain(db, catalog, APPROVALS if approvals is None else approvals, sessions=sessions)
        finally:
            db.close()
        if previews is not None:
            previews(copy)
        db = open_store(copy)
        try:
            write_entries(db)
        finally:
            db.close()
        return {r.id for r in asyncio.run(_verified(own, lambda _: copy, catalog))}


async def _verified(
    records: Sequence[SessionRecord], target: Callable[[SessionRecord], Path], catalog: Catalog
) -> list[SessionRecord]:
    """The ``records`` that replay green on the store ``target`` names for each."""
    kept: list[SessionRecord] = []
    for record in records:
        store = target(record)
        if not store.exists():
            continue
        harness = relate.connect(str(store), read_only=True)
        try:
            async with McpExecutor.open(store) as executor:
                result = await replay(record, db=harness, catalog=catalog, executor=executor, store=store)
        finally:
            harness.close()
        if result.ok:
            kept.append(record)
    return kept


def write_agent_ledger(ctx: BuildContext, previews: Callable[[Path], object] | None = None) -> dict[str, int]:
    """Post-build hook: the packaged sessions' judgments and approvals, after fault detection and M&V."""
    label = bundle_path(ctx.root, ctx.store_id).relative_to(ctx.root).as_posix()
    return ledger_from_sessions(ctx.work_dir, SESSIONS, label=label, root=ctx.root, previews=previews)


def write_hotel_agent_ledger(
    ctx: BuildContext, previews: Callable[[Path], object] | None = None
) -> dict[str, int]:
    """Post-build hook on the hotel: the judgments of the sessions recorded against the hotel itself.

    A session recorded on the campus is about the campus, so it is left out rather than verified
    elsewhere and written here. No approvals file names a hotel card, so none is applied: the
    hotel's ledger holds no decision or grade that nobody made.
    """
    label = bundle_path(ctx.root, ctx.store_id).relative_to(ctx.root).as_posix()
    return ledger_from_sessions(
        ctx.work_dir,
        SESSIONS,
        label=label,
        root=ctx.root,
        approvals=None,
        own_only=True,
        by_cause=True,
        previews=previews,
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
        cards = build_cards(db, catalog, at=store_instant(db, catalog), by_cause=by_cause)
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
    db: relate.Connection,
    catalog: Catalog,
    approvals: Path | None = APPROVALS,
    *,
    sessions: Path | None = None,
    records: Mapping[str, SessionRecord] | None = None,
) -> dict[str, int]:
    """Write the store's ledger chain in the fixed order a build applies events.

    First what the sessions and the inbox wrote, in time order (``judgment_written``,
    ``card_created``); then the committed approvals as commands, in time order (``decided``),
    each card M&V verified (``outcome_recorded``) and each judgment graded (``graded``). The
    commands are those of the sessions in ``sessions`` (default: the packaged ones) the store
    carries, or of ``records``, and the approvals file's standing notes. After them memory's
    verdict on every card is recorded again, as of the store's own instant, since a note changes
    what the inbox shows.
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
    waiting: list[str] = []
    plan = None if approvals is None else load_approvals(approvals)
    if plan is not None:
        if records is None:
            records = {r.id: r for r in carried(db, catalog, _records(sessions or SESSIONS))}
        verify_card = catalog.get("card_verify").statement
        for command in approval_commands(db, plan, records, waiting=waiting):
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
    if decided:
        with transaction(db):
            refresh(db, catalog, at=store_instant(db, catalog) or plan_time(plan))
    with transaction(db):
        for r in db.execute(_GRADED).fetchall():
            payload = {"judgment": str(r["id"]), "outcome": str(r["outcome"]), "verdict": str(r["verdict"])}
            append(db, catalog, "graded", str(r["id"]), at=_instant(r["at"]), payload=payload)
    chain = head(db)
    if waiting:
        log("agent.commands_waiting", commands=waiting, why="their card is not in this store yet")
    return {
        "LedgerEvent": 0 if chain is None else chain.seq + 1,
        "Decision": decided,
        "card_verified": verified,
        "commands_waiting": len(waiting),
    }


def plan_time(plan: Approvals | None) -> dt.datetime:
    """For a store without daily profiles: the approvals file's grading time, else the clock."""
    return plan.graded_at if plan is not None else dt.datetime.now(dt.UTC)


def _instant(text: object) -> dt.datetime:
    """A Relate date-time as text (``...+03:00[Asia/Qatar]``) as an aware datetime."""
    return dt.datetime.fromisoformat(str(text).split("[", 1)[0])
