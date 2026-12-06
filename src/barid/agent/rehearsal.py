"""Rehearse the recording plan on a cheaper model, and promote sessions from the rehearsal.

A rehearsal records the plan's sessions on another model (Haiku by default) into a scratch folder,
then runs everything a paid run does next, on copies: the approvals file, a build of each store
that carries the sessions, the web export and the acceptance checks. It never writes to the
committed sessions, the committed approvals or a committed store.

Its verdict keeps two kinds of result apart:

pipeline
    what Barid must get right whatever the model answers: each session recorded and saved,
    verified when each store that carries it is built, the people's commands after it applied,
    and shipped in the web export of its site. A failure here is a defect of the tool.
quality
    what a weaker model may get wrong: the acceptance checks (:mod:`barid.agent.acceptance`) and
    signals computed without a model: precision and recall of the entities the answer names
    (against the evaluation's ground truth, or the hotel golden question's ``entities``), the tool
    calls, the calls the guard refused, whether Explore repaired a statement, and the cost. Beside
    each session stand the same signals for the committed recording with the same id.

A known pipeline issue is labelled, not hidden: a session that called ``search`` may not verify
in a fresh build of the store it was recorded on, because the build writes the ledger before the
inbox cards and search also returns cards. Such a session reads "known: search before cards".

:func:`promote` copies chosen rehearsal sessions into the sessions folder exactly as recorded,
each keeping its own model. A normal run counts a session recorded on any allowed model under
today's prompt as done, so a promoted session is not recorded again.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

import relate
import yaml

from barid.agent import build
from barid.agent.acceptance import Verdict, accept, check_record
from barid.agent.build import ledger_from_sessions, record_chain
from barid.agent.cost import price_of
from barid.agent.eval import CampusScenario, Question, load_questions, score, truth
from barid.agent.horizon import store_horizon
from barid.agent.inbox import build_cards
from barid.agent.ledger import judgment_id
from barid.agent.recording import (
    Plan,
    PlanError,
    PlannedSession,
    Run,
    Runner,
    Step,
    StoreFacts,
    card_findings,
    check_plan,
    finding_for_card,
    plan_rows,
    record_plan,
    shows,
    write_follow_ups,
)
from barid.agent.session import SessionRecord, carried_by, load_session
from barid.agent.settings import ALLOWED_MODELS, APPROVALS, SESSIONS
from barid.catalog import Catalog
from barid.store import clone, open_store

__all__ = [
    "BUILDS",
    "KNOWN_SEARCH",
    "QUALITY",
    "REHEARSAL_MODEL",
    "Check",
    "Exporter",
    "Rehearsal",
    "SessionResult",
    "Signals",
    "golden_scores",
    "promote",
    "quality_checks",
    "rehearse",
    "render",
    "signals",
]

REHEARSAL_MODEL = "claude-haiku-5-5"
GOLDEN = Path(__file__).with_name("golden_hotel.yaml")

SNAPSHOT = "stores/qa-doh-campus-2025.rl"
CAMPUS = "stores/qa-doh-campus.rl"
HOTEL = "stores/qa-doh-hotel.rl"
BUILDS: dict[str, bool] = {SNAPSHOT: False, CAMPUS: False, HOTEL: True}
"""The stores a rehearsal builds copies of, each with whether its inbox gives guest rooms one card
per cause (the hotel's build hook does, :func:`barid.agent.build.write_hotel_inbox_cards`). The
snapshot is built only when a session was recorded on it."""

KNOWN_SEARCH = "known: search before cards"

Status = Literal["ok", "fail", "known", "n/a"]
Exporter = Callable[[relate.Connection, Path], bytes]
"""The web export of a store's sessions (:func:`barid.export.sessions.sessions_json`). The export
sits above the agent in the layers, so the caller passes it in."""


@dataclass(frozen=True, slots=True)
class Check:
    """One cell of the verdict: what was checked, how it came out, and why."""

    name: str
    status: Status
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Signals:
    """What a recording shows without a model: how well it named the right things, and its effort."""

    model: str
    precision: float | None
    recall: float | None
    calls: int
    refused: int
    repaired: bool
    cost_usd: float | None
    seconds: float


@dataclass(slots=True)
class SessionResult:
    """One planned session in the rehearsal, and the committed recording with the same id."""

    id: str
    site: str
    pipeline: list[Check]
    quality: list[Check] = field(default_factory=list[Check])
    signals: Signals | None = None
    committed_quality: list[Check] = field(default_factory=list[Check])
    committed: Signals | None = None

    @property
    def pipeline_ok(self) -> bool:
        return all(c.status != "fail" for c in self.pipeline)


@dataclass(slots=True)
class Rehearsal:
    """What a rehearsal recorded, built and found."""

    model: str
    out: Path
    run: Run
    session_cap: float
    total_cap: float
    chained: bool = False
    """Whether the chain ran (not for a dry run or a refused consent)."""
    built: dict[str, Path] = field(default_factory=dict[str, Path])
    results: list[SessionResult] = field(default_factory=list[SessionResult])
    problems: list[str] = field(default_factory=list[str])
    """Pipeline failures that belong to no one session (the approvals file, a store build)."""

    @property
    def pipeline_ok(self) -> bool:
        return not self.problems and all(r.pipeline_ok for r in self.results)


# --- The rehearsal ------------------------------------------------------------------------------


def rehearse(
    plan: Plan,
    *,
    out: Path,
    model: str = REHEARSAL_MODEL,
    root: Path,
    catalog: Catalog,
    say: Callable[[str], None],
    runner: Runner | None = None,
    consent: Callable[[Run], bool],
    only: Sequence[str] | None = None,
    dry_run: bool = False,
    campus: CampusScenario | None = None,
    export: Exporter | None = None,
    committed: Path = SESSIONS,
    approvals: Path = APPROVALS,
) -> Rehearsal:
    """Record the plan on ``model`` into ``out / "sessions"`` and run the chain on copies under ``out``.

    The plan's caps are scaled to ``model``'s prices. ``consent`` is asked once before the first
    call, as for a paid run; ``dry_run`` prints the plan and its cost and stops. ``campus`` (the
    scenario file, as ``barid agent eval`` loads it) gives the campus questions' precision and
    recall; ``export`` the web export. ``committed`` is the sessions folder to compare with.
    """
    if model not in ALLOWED_MODELS:
        msg = f"{model!r} is not one of {', '.join(ALLOWED_MODELS)}"
        raise PlanError(msg)
    sessions = _scratch(out, committed=committed, approvals=approvals)
    _refuse_other_models(sessions, model, only)
    scale = price_of(model).cache_write / price_of(plan.model).cache_write
    on_model = plan.model_copy(update={"model": model})
    session_cap, total_cap = plan.session_cap_usd * scale, plan.total_cap_usd * scale
    given: list[bool] = []

    def ask(run: Run) -> bool:
        given.append(consent(run))
        return given[-1]

    run = record_plan(
        on_model,
        root=root,
        sessions=sessions,
        session_cap=session_cap,
        total_cap=total_cap,
        only=only,
        dry_run=dry_run,
        consent=ask,
        say=say,
        runner=runner,
        catalog=catalog,
    )
    rehearsal = Rehearsal(model, out, run, session_cap, total_cap)
    if dry_run or given == [False]:
        return rehearsal
    rehearsal.chained = True
    _chain(
        rehearsal,
        on_model,
        root=root,
        catalog=catalog,
        say=say,
        campus=campus,
        export=export,
        approvals=approvals,
    )
    _compare(rehearsal, on_model, root=root, catalog=catalog, campus=campus, committed=committed)
    return rehearsal


def _scratch(out: Path, *, committed: Path, approvals: Path) -> Path:
    """``out / "sessions"``, refused where it would write into the committed sessions or approvals."""
    target = out.resolve()
    folder = committed.resolve()
    if target.is_relative_to(folder) or (target / "sessions") == folder:
        msg = f"{out}: a rehearsal never writes into the committed sessions folder {committed}"
        raise PlanError(msg)
    if (target / "approvals.yaml") == approvals.resolve():
        msg = f"{out}: a rehearsal never rewrites the committed {approvals.name}"
        raise PlanError(msg)
    return out / "sessions"


def _refuse_other_models(sessions: Path, model: str, only: Sequence[str] | None) -> None:
    """A rehearsal folder holds one model's sessions: a record on another model would count as done."""
    other: list[str] = []
    for path in sorted(sessions.glob("*.json")):
        if only and path.stem not in only:
            continue
        try:
            record = load_session(path)
        except ValueError:
            continue
        if record.model != model:
            other.append(f"{path.stem} ({record.model})")
    if other:
        msg = f"{sessions} holds sessions on another model: {', '.join(other)}; rehearse into another folder"
        raise PlanError(msg)


@dataclass(frozen=True, slots=True)
class _Store:
    label: str
    sites: frozenset[str]
    last_day: dt.date | None
    by_cause: bool

    @property
    def name(self) -> str:
        return Path(self.label).stem


_SITES = "MATCH (s:Site) RETURN s.id AS id ORDER BY id LIMIT 10"


def _store(root: Path, label: str, catalog: Catalog) -> _Store:
    db = relate.connect(str(root / label), read_only=True)
    try:
        sites = frozenset(str(r["id"]) for r in db.execute(_SITES).fetchall())
        horizon = store_horizon(db, catalog)
    finally:
        db.close()
    return _Store(label, sites, None if horizon is None else horizon.last_day, BUILDS[label])


@dataclass(slots=True)
class _Built:
    """One store copy after its build: what it verified and what its export ships."""

    store: _Store
    path: Path
    carried: list[str]
    verified: set[str]
    """The carried sessions whose every judgment the store holds."""
    empty: set[str]
    """The carried sessions with no findings: no judgment shows whether they verified."""
    stale: int
    """The build's own count of the sessions that did not verify."""
    shipped: set[str] | None
    export_error: str | None


def _chain(
    rehearsal: Rehearsal,
    plan: Plan,
    *,
    root: Path,
    catalog: Catalog,
    say: Callable[[str], None],
    campus: CampusScenario | None,
    export: Exporter | None,
    approvals: Path,
) -> None:
    out, sessions = rehearsal.out, rehearsal.out / "sessions"
    planned = [r.session for r in rehearsal.run.rows]
    records: dict[str, SessionRecord] = {}
    for session in planned:
        check, record = _recorded(session, sessions, rehearsal)
        result = SessionResult(session.id, session.site, [check])
        rehearsal.results.append(result)
        if record is not None:
            records[session.id] = record
    chosen = [s for s in planned if s.id in records]
    if not chosen:
        return

    # The approvals file, from a copy of the committed one: written as a paid run writes it.
    scratch = out / "approvals.yaml"
    shutil.copyfile(approvals, scratch)
    writable, skipped = _writable(plan, chosen, records, root=root)
    try:
        write_follow_ups(writable, sessions, scratch, root=root)
    except ValueError as exc:
        rehearsal.problems.append(f"the approvals file could not be written: {exc}")
        return

    # A copy of each store that carries a session, built from only the sessions it carries.
    stores = [_store(root, label, catalog) for label in BUILDS]
    built: list[_Built] = []
    for store in stores:
        if store.label == SNAPSHOT and not any(r.store == SNAPSHOT for r in records.values()):
            continue
        carried = [r for r in records.values() if carried_by(r, sites=store.sites, last_day=store.last_day)]
        if not carried:
            continue
        try:
            done = _build_copy(
                store, carried, out, scratch, sessions, root=root, catalog=catalog, export=export
            )
        except Exception as exc:
            # A failed build is a pipeline failure: reported in the verdict, and the next store built.
            rehearsal.problems.append(f"{store.name}: the build failed: {type(exc).__name__}: {exc}")
            continue
        built.append(done)
        rehearsal.built[store.label] = done.path
        say(
            f"built {store.name}: {len(done.carried)} sessions carried, {len(done.verified)} verified, "
            f"{done.stale} stale"
        )

    verdicts = {
        v.session: v
        for v in accept(
            plan,
            sessions=sessions,
            root=root,
            catalog=catalog,
            only=[s.id for s in chosen],
            built=rehearsal.built,
        )
    }
    questions = {q.id: q for q in load_questions()}
    golden = _golden()
    for result in rehearsal.results:
        record = records.get(result.id)
        if record is None:
            continue
        session = next(s for s in chosen if s.id == result.id)
        result.pipeline += _pipeline(session, record, built, skipped.get(session.id, []), export)
        result.quality = quality_checks(verdicts[result.id], session)
        result.signals = _signals_at(
            record, root, catalog=catalog, campus=campus, questions=questions, golden=golden
        )


def _recorded(
    session: PlannedSession, sessions: Path, rehearsal: Rehearsal
) -> tuple[Check, SessionRecord | None]:
    path = sessions / f"{session.id}.json"
    if session.id in rehearsal.run.not_started:
        return Check("recorded", "fail", "not started: one more session could pass the total cap"), None
    if not path.exists():
        return Check("recorded", "fail", f"{path.name} was not saved"), None
    try:
        record = load_session(path)
    except ValueError as exc:
        return Check("recorded", "fail", f"{path.name} does not load: {exc}"), None
    wrong = [
        f"{what} {got!r}, planned {want!r}"
        for what, got, want in (
            ("model", record.model, rehearsal.model),
            ("store", record.store, session.store),
            ("site", record.site, session.site),
            ("id", record.question_id, session.id),
        )
        if got != want
    ]
    if wrong:
        return Check("recorded", "fail", "; ".join(wrong)), record
    return Check("recorded", "ok"), record


def _writable(
    plan: Plan, chosen: Sequence[PlannedSession], records: Mapping[str, SessionRecord], *, root: Path
) -> tuple[Plan, dict[str, list[str]]]:
    """The plan cut to the recorded sessions, without the graded approvals no finding can carry.

    An approval graded by its work order names the finding that explains its card; a weaker model's
    answer may have none, which is a matter of quality (the acceptance check ``card`` fails), not a
    reason to stop the chain.
    """
    kept: list[PlannedSession] = []
    skipped: dict[str, list[str]] = {}
    for session in chosen:
        steps: list[Step] = []
        for step in session.after:
            if step.graded and not _explained(records[session.id], str(step.card), root / session.store):
                skipped.setdefault(session.id, []).append(step.id)
                continue
            steps.append(step)
        kept.append(session.model_copy(update={"after": steps}))
    return plan.model_copy(update={"sessions": kept}), skipped


def _explained(record: SessionRecord, card: str, store: Path) -> bool:
    db = relate.connect(str(store), read_only=True)
    try:
        found = card_findings(db, card)
    finally:
        db.close()
    return found is not None and finding_for_card(record, found[1]) is not None


@contextmanager
def _build_sessions(folder: Path) -> Generator[None]:
    """Point the store build at ``folder`` while it runs.

    :func:`barid.agent.build.record_chain` reads the sessions folder from the module global
    ``barid.agent.build.SESSIONS`` until it takes a parameter, so it is set here and put back.
    """
    saved = build.SESSIONS
    build.SESSIONS = folder
    try:
        yield
    finally:
        build.SESSIONS = saved


_STRIPPED = ("InboxItem", "LedgerEvent", "Decision", "Feedback")
"""What a copy loses so that its build meets it as a fresh build would: no cards and no ledger yet."""


def _build_copy(
    store: _Store,
    carried: Sequence[SessionRecord],
    out: Path,
    approvals: Path,
    sessions: Path,
    *,
    root: Path,
    catalog: Catalog,
    export: Exporter | None,
) -> _Built:
    """The agent's steps of a store build, on a copy: the ledger, then the cards and the chain."""
    folder = out / "builds" / store.name / "sessions"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    for record in carried:
        shutil.copyfile(sessions / f"{record.id}.json", folder / f"{record.id}.json")
    copy = clone(root / store.label, out / "stores" / store.name, overwrite=True)
    db = open_store(copy)
    try:
        for label in _STRIPPED:
            db.execute(f"MATCH (n:{label}) DETACH DELETE n").consume()
    finally:
        db.close()
    counts = ledger_from_sessions(copy, folder, label=store.label, root=root, approvals=approvals)
    db = open_store(copy)
    try:
        with _build_sessions(folder):
            build_cards(db, catalog, by_cause=store.by_cause)
            record_chain(db, catalog, approvals)
    finally:
        db.close()
    db = relate.connect(str(copy), read_only=True)
    try:
        verified = {r.id for r in carried if r.diagnosis.findings and _holds_judgments(db, r)}
        shipped, error = _shipped(db, sessions, export, out / "builds" / store.name)
    finally:
        db.close()
    return _Built(
        store,
        copy,
        [r.id for r in carried],
        verified,
        {r.id for r in carried if not r.diagnosis.findings},
        counts["agent_sessions_stale"],
        shipped,
        error,
    )


_JUDGED = "MATCH (j:Judgment) WHERE j.id IN $ids RETURN count(j) AS n LIMIT 1"


def _holds_judgments(db: relate.Connection, record: SessionRecord) -> bool:
    """Whether the store holds every judgment of ``record``."""
    ids = [judgment_id(record.id, i, f.claim) for i, f in enumerate(record.diagnosis.findings)]
    return int(db.execute(_JUDGED, {"ids": ids}).fetchall()[0]["n"]) == len(ids)


_IN_STORE = "MATCH (j:Judgment) WHERE j.session IS NOT NULL RETURN DISTINCT j.session AS session LIMIT 1000"


def _shipped(
    db: relate.Connection, sessions: Path, export: Exporter | None, where: Path
) -> tuple[set[str] | None, str | None]:
    """The sessions the store's web export ships, and why it refused, if it did.

    Without an exporter, the sessions the store holds judgments of: the export's own selection.
    """
    if export is None:
        return {str(r["session"]) for r in db.execute(_IN_STORE).fetchall()}, None
    try:
        data = export(db, sessions)
    except ValueError as exc:
        return None, str(exc)
    (where / "sessions.json").write_bytes(data)
    shipped = cast("list[dict[str, Any]]", json.loads(data)["sessions"])
    return {str(s["record"]["id"]) for s in shipped}, None


# --- The pipeline checks -------------------------------------------------------------------------


def _pipeline(
    session: PlannedSession,
    record: SessionRecord,
    built: Sequence[_Built],
    skipped: Sequence[str],
    export: Exporter | None,
) -> list[Check]:
    carrying = [b for b in built if record.id in b.carried]
    stale: dict[str, Status] = {b.store.label: _stale(record, b) for b in carrying}
    return [
        _verified_check(carrying, stale),
        _follow_ups_check(session, carrying, stale, skipped),
        _exported_check(record, built, stale, export),
    ]


def _stale(record: SessionRecord, done: _Built) -> Status:
    """How the session fared in one build: ok, fail, known (the labelled search issue) or n/a."""
    if record.id in done.verified:
        return "ok"
    if record.id in done.empty:
        # No judgment shows it; the build's stale count tells when it settles every such session.
        seen = len(done.carried) - len(done.verified) - len(done.empty)
        if done.stale == seen:
            return "ok"
        if done.stale != seen + len(done.empty):
            return "n/a"
    if shows(record, "search") and record.store == done.store.label:
        return "known"
    return "fail"


_WORDS: dict[Status, str] = {
    "ok": "verified",
    "fail": "stale",
    "known": f"stale ({KNOWN_SEARCH})",
    "n/a": "no findings to show it",
}
_ORDER: tuple[Status, ...] = ("fail", "known", "ok")


def _verified_check(carrying: Sequence[_Built], stale: Mapping[str, Status]) -> Check:
    if not carrying:
        return Check("verified", "fail", "no built store carries it")
    detail = ", ".join(f"{b.store.name}: {_WORDS[stale[b.store.label]]}" for b in carrying)
    return Check("verified", _worst(stale.values()), detail)


def _worst(statuses: Iterable[Status]) -> Status:
    found = set(statuses)
    for status in _ORDER:
        if status in found:
            return status
    return "n/a"


_DECIDED = "MATCH (d:Decision {id: $id}) RETURN count(d) AS n LIMIT 1"
_NOTED = "MATCH (f:Feedback {id: $id}) RETURN count(f) AS n LIMIT 1"
_RETRACTED = "MATCH (f:Feedback {id: $id}) WHERE f.closed_by = $by RETURN count(f) AS n LIMIT 1"
_APPROVED = """
MATCH (j:Judgment {session: $session})
WHERE j.approved_at IS NOT NULL
OPTIONAL MATCH (c:InboxItem)-[:EXPLAINED_BY]->(j)
OPTIONAL MATCH (d:Decision {kind: 'approve'})-[:DECIDES]->(c)
RETURN count(DISTINCT j) AS judgments, count(DISTINCT c) AS cards, count(DISTINCT d) AS decided
LIMIT 1
"""


def _follow_ups_check(
    session: PlannedSession, carrying: Sequence[_Built], stale: Mapping[str, Status], skipped: Sequence[str]
) -> Check:
    """Each step after the answer is applied in the built stores that carry the session and whose
    data reaches the step's day (for a graded approval, the day its work began).

    A command follows the card the session's finding explains when the store names its card
    otherwise, so a command is required only where the store holds its card; a graded approval
    wherever the session verified.
    """
    if not session.after:
        return Check("follow-ups", "n/a")
    steps = [s for s in session.after if s.id not in skipped]
    notes = [f"{s} not written: no finding explains its card (see quality: card)" for s in skipped]
    cards = {s.id: s.card for s in session.after}
    statuses: list[Status] = []
    applied = 0
    for step in steps:
        card = str(cards[step.note] if step.note else step.card)
        day = step.applied_on or step.at.date()
        outcomes: list[Status] = []
        for done in carrying:
            if done.store.last_day is None or day > done.store.last_day:
                continue
            db = relate.connect(str(done.path), read_only=True)
            try:
                present = _applied(db, step, session.id)
                holds = card_findings(db, card) is not None
            finally:
                db.close()
            if present:
                outcomes.append("ok")
            elif step.graded and stale[done.store.label] != "ok":
                # An approval applies only to a session that verified in the store.
                outcomes.append("known" if stale[done.store.label] == "known" else "fail")
                notes.append(f"{step.id} not applied in {done.store.name}: the session is stale there")
            elif step.graded or holds:
                outcomes.append("fail")
                notes.append(f"{step.id} not applied in {done.store.name}")
        if not outcomes:
            outcomes.append("fail")
            notes.append(f"{step.id}: applied in no built store")
        applied += all(o == "ok" for o in outcomes)
        statuses += outcomes
    detail = f"{applied}/{len(steps)} applied" + "".join(f"; {n}" for n in notes)
    return Check("follow-ups", _worst(statuses) if statuses else "n/a", detail)


def _applied(db: relate.Connection, step: Step, session: str) -> bool:
    if step.graded:
        # The judgment approved, and an approve decision on each card it explains, if any.
        row = db.execute(_APPROVED, {"session": session}).fetchall()[0]
        return bool(int(row["judgments"])) and (not int(row["cards"]) or bool(int(row["decided"])))
    if step.kind == "approve":
        rows = db.execute(_DECIDED, {"id": f"D-{step.id}"}).fetchall()
    elif step.kind == "retract":
        rows = db.execute(_RETRACTED, {"id": f"F-{step.note}", "by": step.id}).fetchall()
    else:
        rows = db.execute(_NOTED, {"id": f"F-{step.id}"}).fetchall()
    return bool(int(rows[0]["n"]))


def _exported_check(
    record: SessionRecord, built: Sequence[_Built], stale: Mapping[str, Status], export: Exporter | None
) -> Check:
    """Shipped by the export of every built store that verified it, and by no store of another site."""
    statuses: list[Status] = []
    notes: list[str] = []
    for done in built:
        if done.export_error is not None:
            statuses.append("fail")
            notes.append(f"{done.store.name}: the export refused: {done.export_error}")
            continue
        shipped = record.id in (done.shipped or set())
        status = stale.get(done.store.label)
        if status is None:
            if shipped:
                statuses.append("fail")
                notes.append(f"{done.store.name} ships it but does not carry it")
        elif status == "ok" and record.diagnosis.findings:
            statuses.append("ok" if shipped else "fail")
            notes.append(f"{done.store.name}: {'shipped' if shipped else 'not shipped'}")
        elif status == "known":
            statuses.append("known")
            notes.append(f"{done.store.name}: not shipped ({KNOWN_SEARCH})")
    if export is None:
        notes.append("by the export's selection (no exporter given)")
    return Check("exported", _worst(statuses) if statuses else "n/a", "; ".join(notes))


# --- The quality checks --------------------------------------------------------------------------

QUALITY = (
    "answer",
    "capability",
    "card",
    "first sentence",
    "dates",
    "shareable",
    "cost and time",
    "judgments",
)
"""The acceptance checks, as the rehearsal's table names them."""


def _kind(problem: str) -> str:
    if ": finding " in problem and " judgment " in problem:
        return "judgments"
    prefixes = {
        "does not show": "capability",
        "has no structured answer": "answer",
        "the first sentence": "first sentence",
        "names dates after": "dates",
        "holds ": "shareable",
        "calls ": "cost and time",
        "carries no session cost": "cost and time",
        "cost $": "cost and time",
        "no price for": "cost and time",
        "no finding cites": "card",
    }
    return next((kind for prefix, kind in prefixes.items() if problem.startswith(prefix)), "other")


def quality_checks(verdict: Verdict, planned: PlannedSession) -> list[Check]:
    """The acceptance verdict as one check per kind; a card no finding explains fails here even
    where no one acted on it (the acceptance check only notes it then)."""
    found: dict[str, list[str]] = {}
    for problem in verdict.problems:
        found.setdefault(_kind(problem), []).append(problem)
    checks: list[Check] = []
    for name in (*QUALITY, "other"):
        if name in found:
            checks.append(Check(name, "fail", "; ".join(found[name])))
        elif name == "card" and planned.card is None:
            checks.append(Check(name, "n/a", "no card planned"))
        elif name == "card":
            note = next((n for n in verdict.notes if str(planned.card) in n), "")
            checks.append(Check(name, "ok" if " explains " in note else "fail", note))
        elif name == "judgments" and not any("judgments checked" in n for n in verdict.notes):
            checks.append(Check(name, "n/a", "carried by no built store"))
        elif name != "other":
            checks.append(Check(name, "ok"))
    return checks


def _golden() -> dict[str, list[str]]:
    items = cast("list[dict[str, Any]]", yaml.safe_load(GOLDEN.read_text(encoding="utf-8")))
    return {str(q["id"]): [str(e) for e in q.get("entities") or []] for q in items}


def _ratio(numerator: int, denominator: int) -> float | None:
    return None if denominator == 0 else round(numerator / denominator, 3)


_PLACES = (
    "MATCH (s:Site) OPTIONAL MATCH (b:Building) RETURN collect(DISTINCT s.id) + collect(DISTINCT b.id) AS ids"
)


def golden_scores(
    record: SessionRecord, entities: Sequence[str], *, db: relate.Connection, catalog: Catalog
) -> tuple[float | None, float | None]:
    """Precision and recall of a hotel answer against its golden question's ``entities``.

    The answer names its entity ids and the equipment of the faults it cites (as the campus
    evaluation counts them). A golden entity is found when the answer names it, cites it, cites a
    fault of it (its rule or its equipment) or cites a finding of a golden card. A named entity is
    correct when it is golden, the site or a building, or the equipment of a cited fault that
    finds a golden entity.
    """
    golden = set(entities)
    findings = record.diagnosis.findings
    faults = sorted({f for x in findings for f in x.fault_ids})
    rows = (
        db.execute(catalog.get("agent_fault_severity").statement, {"ids": faults}).fetchall()
        if faults
        else []
    )
    on = {str(r["fault"]): (str(r["rule"]), str(r["equipment"])) for r in rows}
    cards: dict[str, set[str]] = {}
    for card in (g for g in golden if g.startswith("C-")):
        held = card_findings(db, card)
        cards[card] = set() if held is None else set(held[1])
    covered = set[str]().union(*cards.values())

    def golden_fault(fault: str) -> bool:
        rule, equipment = on.get(fault, ("", ""))
        return fault in golden or fault in covered or rule in golden or equipment in golden

    named = {e for x in findings for e in x.entity_ids} | {equipment for _, equipment in on.values()}
    places = {str(i) for i in db.execute(_PLACES).fetchall()[0]["ids"] or []}
    correct = golden | places | {on[f][1] for f in on if golden_fault(f)}
    rules = {rule for rule, _ in on.values()}
    cited = set(faults)
    found = {g for g in golden if g in named | cited | rules or cards.get(g, set()) & cited}
    return _ratio(len(named & correct), len(named)), _ratio(len(found), len(golden))


def signals(
    record: SessionRecord,
    *,
    db: relate.Connection,
    catalog: Catalog,
    campus: CampusScenario | None,
    questions: Mapping[str, Question],
    golden: Mapping[str, Sequence[str]],
) -> Signals:
    """The record's signals; ``db`` is the store it was asked of."""
    precision = recall = None
    if record.id in questions and campus is not None:
        question = questions[record.id]
        scored = score(
            question,
            record,
            diagnosis=record.diagnosis,
            expected=truth(question, campus),
            db=db,
            catalog=catalog,
            replay_ok=True,
        )
        precision, recall = scored.precision, scored.recall
    elif record.id in golden:
        precision, recall = golden_scores(record, golden[record.id], db=db, catalog=catalog)
    return Signals(
        model=record.model,
        precision=precision,
        recall=recall,
        calls=len(record.tool_calls),
        refused=sum(1 for c in record.tool_calls if c.decision == "deny"),
        repaired=shows(record, "explore_repair"),
        cost_usd=record.usage.cost_usd,
        seconds=round(record.usage.duration_ms / 1000, 1),
    )


def _signals_at(
    record: SessionRecord,
    root: Path,
    *,
    catalog: Catalog,
    campus: CampusScenario | None,
    questions: Mapping[str, Question],
    golden: Mapping[str, Sequence[str]],
) -> Signals:
    """:func:`signals` on the store the record was asked of."""
    db = relate.connect(str(root / record.store), read_only=True)
    try:
        return signals(record, db=db, catalog=catalog, campus=campus, questions=questions, golden=golden)
    finally:
        db.close()


def _compare(
    rehearsal: Rehearsal,
    plan: Plan,
    *,
    root: Path,
    catalog: Catalog,
    campus: CampusScenario | None,
    committed: Path,
) -> None:
    """The committed recording of each rehearsed id: its acceptance checks and its signals."""
    planned = {s.id: s for s in plan.sessions}
    questions = {q.id: q for q in load_questions()}
    golden = _golden()
    for result in rehearsal.results:
        path = committed / f"{result.id}.json"
        if not path.exists():
            continue
        try:
            record = load_session(path)
        except ValueError:
            continue
        store = root / record.store
        if not store.exists():
            continue
        db = relate.connect(str(store), read_only=True)
        try:
            verdict = check_record(record, planned[result.id], db=db, catalog=catalog)
        finally:
            db.close()
        result.committed_quality = quality_checks(verdict, planned[result.id])
        result.committed = _signals_at(
            record, root, catalog=catalog, campus=campus, questions=questions, golden=golden
        )


# --- The verdict ---------------------------------------------------------------------------------

_MARK: dict[Status, str] = {"ok": "ok", "fail": "FAIL", "known": "known", "n/a": "-"}
_SHORT = {"first sentence": "first", "cost and time": "cost", "capability": "shows", "shareable": "share"}


def _model(name: str) -> str:
    return name.removeprefix("claude-").split("-", 1)[0]


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{100 * value:.0f}%"


def _quality_row(label: str, checks: Sequence[Check], s: Signals | None) -> str:
    marks = {c.name: _MARK[c.status] for c in checks}
    cells = " ".join(f"{marks.get(name, '-'):<{len(_SHORT.get(name, name))}}" for name in QUALITY)
    if s is None:
        return f"{label:<17} {'':<6} {cells}"
    cost = "-" if s.cost_usd is None else f"${s.cost_usd:.4f}"
    return (
        f"{label:<17} {_model(s.model):<6} {cells}  {_pct(s.precision):>5} {_pct(s.recall):>6} "
        f"{s.calls:>5} {s.refused:>7} {'yes' if s.repaired else 'no':>6} {cost:>9} {s.seconds:>6}"
    )


def render(rehearsal: Rehearsal) -> list[str]:
    """The verdict: the pipeline (defects of the tool) apart from the quality (of the model's answers)."""
    run = rehearsal.run
    lines = [
        f"Rehearsal on {rehearsal.model}: {len(run.rows)} sessions in {rehearsal.out / 'sessions'}, "
        f"{len(run.recorded)} recorded now for ${run.spent:.4f}; caps ${rehearsal.session_cap:.4f} a "
        f"session and ${rehearsal.total_cap:.4f} in all (the plan's, scaled to the model's prices).",
    ]
    if not rehearsal.chained:
        return [*lines, "The chain did not run: a dry run, or no consent."]
    names = ", ".join(Path(label).stem for label in rehearsal.built) or "none"
    lines += [f"Store copies built: {names} (under {rehearsal.out / 'stores'}).", ""]
    lines += ["PIPELINE: a failure here is a defect of the tool.", ""]
    pipeline = ("recorded", "verified", "follow-ups", "exported")
    lines.append(f"{'session':<17} " + " ".join(f"{name:<10}" for name in pipeline))
    details: list[str] = []
    for result in rehearsal.results:
        marks = {c.name: _MARK[c.status] for c in result.pipeline}
        lines.append(f"{result.id:<17} " + " ".join(f"{marks.get(name, '-'):<10}" for name in pipeline))
        details += [f"  {result.id} {c.name}: {c.detail}" for c in result.pipeline if c.detail]
    lines += ["", *details, *(f"  {p}" for p in rehearsal.problems)]
    failed = sum(1 for r in rehearsal.results for c in r.pipeline if c.status == "fail") + len(
        rehearsal.problems
    )
    known = sum(1 for r in rehearsal.results for c in r.pipeline if c.status == "known")
    verdict = "green" if failed == 0 else f"{failed} FAILED"
    lines += [f"Pipeline: {verdict}" + (f"; {known} known issues, labelled." if known else "."), ""]

    lines += [
        "QUALITY: a weaker model may fail these; reported, not a pipeline failure. Each session's",
        "committed recording, where there is one, is on the line below it.",
        "",
    ]
    head = " ".join(_SHORT.get(name, name) for name in QUALITY)
    lines.append(
        f"{'session':<17} {'model':<6} {head}  {'prec':>5} {'recall':>6} {'calls':>5} {'refused':>7} "
        f"{'repair':>6} {'cost':>9} {'time s':>6}"
    )
    notes: list[str] = []
    for result in rehearsal.results:
        lines.append(_quality_row(result.id, result.quality, result.signals))
        if result.committed is not None:
            lines.append(_quality_row("  committed", result.committed_quality, result.committed))
        notes += [f"  {result.id} {c.name}: {c.detail}" for c in result.quality if c.status == "fail"]
    lines += ["", *notes]
    return lines


# --- Promotion -----------------------------------------------------------------------------------


def promote(
    plan: Plan,
    *,
    source: Path,
    sessions: Path,
    only: Sequence[str] | None = None,
    force: bool = False,
    root: Path,
    catalog: Catalog,
) -> list[str]:
    """Copy rehearsal sessions from ``source / "sessions"`` into ``sessions`` exactly as recorded.

    Each keeps its own model. A session is refused unless ``force`` when it fails an acceptance
    check, when a normal run would record it again (another store, question, Explore setting or
    prompt), or when ``sessions`` already holds a recording of it under today's prompt. Returns one
    line per session: what was promoted, with its model, or why not.
    """
    rehearsed = source / "sessions"
    if rehearsed.resolve() == sessions.resolve():
        msg = f"{sessions} is the rehearsal's own folder"
        raise PlanError(msg)
    if unknown := sorted(set(only or ()) - {s.id for s in plan.sessions}):
        msg = f"no session {', '.join(unknown)} in the plan"
        raise PlanError(msg)
    problems, stores = check_plan(plan, catalog, root=root)
    if problems:
        raise PlanError("the plan does not match the stores:\n  " + "\n  ".join(problems))
    lines: list[str] = []
    for planned in plan.sessions:
        if only and planned.id not in only:
            continue
        path = rehearsed / f"{planned.id}.json"
        if not path.exists():
            if only:
                lines.append(f"{planned.id}: not rehearsed ({path} is missing)")
            continue
        record = load_session(path)
        target = sessions / path.name
        if target.exists() and target.read_bytes() == path.read_bytes():
            lines.append(f"{planned.id}: already promoted ({record.model})")
            continue
        reasons = _refusals(
            plan, planned, record, stores=stores, folders=(rehearsed, sessions), root=root, catalog=catalog
        )
        if reasons and not force:
            lines.append(f"refused {planned.id} ({record.model}): " + "; ".join(reasons))
            continue
        sessions.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        forced = f", forced past: {'; '.join(reasons)}" if reasons else ""
        lines.append(f"promoted {planned.id} ({record.model}){forced}")
    return lines


def _refusals(
    plan: Plan,
    planned: PlannedSession,
    record: SessionRecord,
    *,
    stores: Mapping[str, StoreFacts],
    folders: tuple[Path, Path],
    root: Path,
    catalog: Catalog,
) -> list[str]:
    """Why ``record`` should not be promoted from the rehearsal folder into the sessions folder
    (``folders``); a normal run decides what is done (:func:`barid.agent.recording.plan_rows`)."""
    rehearsed, sessions = folders
    reasons: list[str] = []
    if not plan_rows(plan, stores, sessions=rehearsed, only=[planned.id])[0].done:
        reasons.append(
            "a normal run would record it again (not the planned store, question or Explore setting "
            "under today's prompt)"
        )
    db = relate.connect(str(root / planned.store), read_only=True)
    try:
        reasons += check_record(record, planned, db=db, catalog=catalog).problems
    finally:
        db.close()
    current = plan_rows(plan, stores, sessions=sessions, only=[planned.id])[0]
    if current.done:
        reasons.append(f"{sessions.name} already holds it under today's prompt, on {current.model}")
    return reasons
