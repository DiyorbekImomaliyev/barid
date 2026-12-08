"""Acceptance checks for recorded sessions: what a paid recording must hold before it ships.

Run automatically after ``barid agent record`` and on demand by ``barid agent accept``. Each check
fails loudly with the session and the reason; a session that fails is listed for recording again,
alone. Before the stores are rebuilt the checks read the recording and the store it was asked of;
once a store carries the session's judgments they also read the judgments and their cards.

Per session:

capability
    every capability the plan names shows in the trace (:data:`barid.agent.recording.CAPABILITIES`):
    the call ran and its result's digest is on the record, so replay can check it.
says
    the answer holds the words the plan asks for (a simulated figure called simulated).
card
    a finding cites the planned card's findings (required where people acted on that card).
first sentence
    the summary's first sentence answers: no preamble, at most 45 words, and a yes/no question
    gets a yes, a no or a negation up front.
dates
    no date in the answer falls after the store's last day of data.
shareable
    no absolute path, e-mail address or API key anywhere in the record (the rule the web export
    applies; :func:`barid.export.sessions.shareable_problems` is the same list).
cost and time
    every tool call carries ``ms`` and ``cost_usd``, and the session its total cost.
judgments (after the rebuild)
    each finding's judgment is in the store and is about something the store holds; in the store
    the session was recorded against, the card the plan names exists, and where people act on it
    (an approval, a note) a judgment of the session explains it and the card is not closed. A
    finding about something no card shows (a meter's daily energy, a capacity, an observation)
    explains no card, and that is no fault: it is counted in a note.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import relate

from barid.agent.approvals import resolve_card
from barid.agent.cost import PRICES, SIDE_CALL_USD, tokens_cost
from barid.agent.horizon import store_horizon
from barid.agent.ledger import judgment_id
from barid.agent.recording import CAPABILITIES, Plan, PlannedSession, card_findings, finding_for_card, shows
from barid.agent.session import CUT_BY_CLI, SessionRecord, load_session
from barid.catalog import Catalog

__all__ = ["Verdict", "accept", "check_judgments", "check_record", "first_sentence"]

OPEN_STATES = frozenset({"new", "approved", "verified", "suppressed"})
"""Card states the inbox shows; a withdrawn or dismissed card is closed."""
_PREAMBLE = re.compile(
    r"^(i\b|i'|let me|based on|to answer|here is|here's|after|looking at|sure|okay|ok\b|great|"
    r"in summary|first,|this (answer|report)|the (data|graph) (shows|suggests) that i)",
    re.IGNORECASE,
)
_YES_NO = re.compile(r"^(is|are|was|were|did|does|do|has|have|can|could|should|will)\b", re.IGNORECASE)
_ANSWERS = re.compile(r"\b(yes|no|not|n't|never|partly|partially|mostly|only)\b", re.IGNORECASE)
_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"


_MONTH_NUMBER = {name: n for n, name in enumerate(_MONTHS.split("|"), start=1)}


def _iso(m: re.Match[str]) -> dt.date:
    return dt.date(int(m[1]), int(m[2]), int(m[3]))


def _written(m: re.Match[str]) -> dt.date:
    return dt.date(int(m[3]), _MONTH_NUMBER[str(m[2])], int(m[1]))


_DATES = (
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), _iso),
    (re.compile(rf"\b(\d{{1,2}}) ({_MONTHS}) (\d{{4}})\b"), _written),
)
_PROBLEMS = (
    (
        "an absolute path",
        re.compile(
            r"(?:^|[\s\"'(=,:\[])(?:/(?:Users|home|root|private|tmp|var|opt|mnt|Volumes)/|[A-Za-z]:\\|~/|file://)"
        ),
    ),
    ("an e-mail address", re.compile(r"[\w.%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")),
    ("an API key", re.compile(r"sk-ant-|ANTHROPIC_API_KEY")),
)


@dataclass(slots=True)
class Verdict:
    session: str
    problems: list[str] = field(default_factory=list[str])
    notes: list[str] = field(default_factory=list[str])

    @property
    def ok(self) -> bool:
        return not self.problems


def first_sentence(text: str) -> str:
    """The summary's first sentence (to the first full stop, question or exclamation mark)."""
    match = re.match(r"\s*(.+?[.!?])(\s|$)", text, re.DOTALL)
    return (match[1] if match else text).strip()


def _texts(record: SessionRecord) -> Iterator[str]:
    yield record.diagnosis.summary
    yield from record.diagnosis.open_questions
    for finding in record.diagnosis.findings:
        yield finding.claim
        yield finding.recommended_action


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def check_record(
    record: SessionRecord, planned: PlannedSession, *, db: relate.Connection, catalog: Catalog
) -> Verdict:
    """Every check that reads the recording and the store it was asked of."""
    verdict = Verdict(record.id)
    problems = verdict.problems
    for capability in planned.shows:
        if not shows(record, capability):
            problems.append(f"does not show {capability}: it never {CAPABILITIES[capability][2]}")
    if record.report is None:
        problems.append(f"has no structured answer ({record.report_error or record.stop_reason})")
    answer = " ".join(_texts(record)).lower()
    if missing := [w for w in planned.says if w.lower() not in answer]:
        problems.append(f"does not say {', '.join(repr(w) for w in missing)}")
    _check_sentence(record, verdict)
    horizon = store_horizon(db, catalog)
    if horizon is not None and (late := _late_dates(record, horizon.last_day, _note_dates(db))):
        problems.append(f"names dates after the store's last day {horizon.last_day}: {', '.join(late)}")
    data = record.model_dump(mode="json")
    found = sorted({what for text in _strings(data) for what, pattern in _PROBLEMS if pattern.search(text)})
    if found:
        problems.append(f"holds {', '.join(found)}")
    problems += _call_problems(record)
    if record.usage.cost_usd is None:
        problems.append("carries no session cost")
    else:
        _check_cost(record, verdict)
    if planned.card is not None:
        held = card_findings(db, planned.card)
        number = None if held is None else finding_for_card(record, held[1])
        acted_on = any(step.card == planned.card and step.graded for step in planned.after)
        if number is None:
            what = f"no finding cites the findings of {planned.card}"
            (problems if acted_on else verdict.notes).append(what)
        else:
            verdict.notes.append(f"finding {number} explains {planned.card}")
    return verdict


def _call_problems(record: SessionRecord) -> list[str]:
    """Each call reached Barid whole, and carries its time and cost."""
    problems: list[str] = []
    if cut := [c.n for c in record.tool_calls if c.error and c.error.startswith(CUT_BY_CLI)]:
        problems.append(f"calls {cut} reached Barid cut by the CLI, so replay cannot check them")
    if untimed := [c.n for c in record.tool_calls if c.ms is None or c.cost_usd is None]:
        problems.append(f"calls {untimed[:8]} carry no ms or cost_usd")
    return problems


COST_TOLERANCE_USD = 0.01
"""How far the cost at the table's prices may be from the cost the SDK reports."""


def _check_cost(record: SessionRecord, verdict: Verdict) -> None:
    """The prompt cache's tokens, and the session's cost at the table's prices against the SDK's."""
    u = record.usage
    first = (
        ""
        if u.first_turn_cache_read is None
        else f"; first turn {u.first_turn_cache_write or 0:,} written, {u.first_turn_cache_read:,} read"
    )
    verdict.notes.append(
        f"cache: {u.cache_creation_tokens:,} tokens written, {u.cache_read_tokens:,} read; "
        f"{u.input_tokens:,} uncached in, {u.output_tokens:,} out{first}"
    )
    if record.model not in PRICES:
        verdict.problems.append(f"no price for {record.model} in barid.agent.cost")
        return
    table = (
        tokens_cost(
            record.model,
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            cache_write=u.cache_creation_tokens,
            cache_read=u.cache_read_tokens,
        )
        + SIDE_CALL_USD
    )
    reported = u.cost_usd or 0.0
    line = f"cost ${table:.4f} at the table's prices, ${reported:.4f} reported by the SDK"
    if abs(table - reported) > COST_TOLERANCE_USD:
        verdict.problems.append(f"{line}: check the {record.model} prices in barid.agent.cost")
    else:
        verdict.notes.append(line)


def _check_sentence(record: SessionRecord, verdict: Verdict) -> None:
    sentence = first_sentence(record.diagnosis.summary)
    if not sentence or _PREAMBLE.match(sentence) or len(sentence.split()) > 45:
        verdict.problems.append(f"the first sentence does not answer: {sentence[:120]!r}")
    elif _YES_NO.match(record.question) and not _ANSWERS.search(sentence):
        verdict.notes.append(f"a yes/no question; check the first sentence answers it: {sentence[:120]!r}")


def _late_dates(record: SessionRecord, last_day: dt.date, held: Collection[dt.date] = ()) -> list[str]:
    """The dates the answer names that fall after ``last_day`` and that the store does not hold
    (``held``: a note's review date or end, which a person wrote before the last day)."""
    return sorted(
        {
            day.isoformat()
            for text in _texts(record)
            for pattern, read in _DATES
            for m in pattern.finditer(text)
            if (day := _day(read, m)) is not None and day > last_day and day not in held
        }
    )


_NOTE_DATES = """
MATCH (n:Feedback)
UNWIND [n.review_at, date(n.valid_to)] AS day
WITH day WHERE day IS NOT NULL
RETURN collect(DISTINCT toString(day)) AS days
"""


def _note_dates(db: relate.Connection) -> set[dt.date]:
    """The days the store's notes name: when each asks for review and when it ends."""
    rows = db.execute(_NOTE_DATES).fetchall()
    return {dt.date.fromisoformat(str(d)[:10]) for d in (rows[0]["days"] if rows else [])}


def _day(read: Callable[[re.Match[str]], dt.date], match: re.Match[str]) -> dt.date | None:
    try:
        return read(match)
    except ValueError:
        return None


_JUDGMENT = """
MATCH (j:Judgment {id: $id})
RETURN j.id AS id,
       COUNT { (j)-[:ABOUT]->() } AS about,
       COLLECT { MATCH (c:InboxItem)-[:EXPLAINED_BY]->(j) RETURN c.id + ' ' + c.state LIMIT 100 } AS cards
LIMIT 1
"""


def check_judgments(
    record: SessionRecord, db: relate.Connection, planned: PlannedSession | None = None
) -> tuple[list[str], list[str]]:
    """In a store that carries the session: problems and notes about its judgments (module docstring)."""
    problems: list[str] = []
    explained: dict[str, str] = {}
    for index, finding in enumerate(record.diagnosis.findings):
        jid = judgment_id(record.id, index, finding.claim)
        rows = db.execute(_JUDGMENT, {"id": jid}).fetchall()
        if not rows:
            problems.append(f"finding {index + 1}: judgment {jid} is not in the store")
            continue
        if not int(rows[0]["about"]):
            problems.append(f"finding {index + 1}: judgment {jid} is about nothing this store holds")
        for entry in rows[0]["cards"]:
            card, state = str(entry).rsplit(" ", 1)
            explained[card] = state
    found = len(record.diagnosis.findings)
    notes = [f"{len(explained)} cards explained by the session's {found} findings"]
    if planned is not None and planned.card is not None:
        problems += _planned_card(planned, explained, db)
    return problems, notes


def _planned_card(planned: PlannedSession, explained: Mapping[str, str], db: relate.Connection) -> list[str]:
    """Where people act on the planned card, a judgment of the session explains it and it is not closed."""
    card = resolve_card(db, str(planned.card))
    if card is None:
        return [f"the planned card {planned.card} is not in the store"]
    acted = any(step.card is not None and resolve_card(db, step.card) == card for step in planned.after)
    if not acted:
        return []
    if card not in explained:
        return [f"people act on {card}, and no judgment of the session explains it"]
    if explained[card] not in OPEN_STATES:
        return [f"people act on {card}, and it is {explained[card]}"]
    return []


_CARRIES = "MATCH (j:Judgment {session: $session}) RETURN count(j) AS n LIMIT 1"


def accept(
    plan: Plan,
    *,
    sessions: Path,
    root: Path,
    catalog: Catalog,
    only: Sequence[str] | None = None,
    built: Mapping[str, Path] | None = None,
) -> list[Verdict]:
    """Check each planned session's recording; with ``built`` (store label to a rebuilt store), also
    the judgments in every rebuilt store of its site that carries it."""
    verdicts: list[Verdict] = []
    for planned in plan.sessions:
        if only and planned.id not in only:
            continue
        path = sessions / f"{planned.id}.json"
        if not path.exists():
            verdicts.append(Verdict(planned.id, [f"is not recorded ({path.name} is missing)"]))
            continue
        record = load_session(path)
        db = relate.connect(str(root / planned.store), read_only=True)
        try:
            verdict = check_record(record, planned, db=db, catalog=catalog)
        finally:
            db.close()
        for label, store in (built or {}).items():
            db = relate.connect(str(store), read_only=True)
            try:
                carries = int(db.execute(_CARRIES, {"session": record.id}).fetchall()[0]["n"])
                if not carries and label == record.store and record.diagnosis.findings:
                    # A session the store it was recorded on does not carry went stale in its build.
                    verdict.problems.append(f"{label}: holds none of its judgments (it did not verify)")
                if carries:
                    # The planned card is the one the answer explained where it was recorded; a later
                    # store may have closed or dropped it once the approved fix covered its finding.
                    problems, notes = check_judgments(record, db, planned if label == record.store else None)
                    verdict.problems += [f"{label}: {p}" for p in problems]
                    verdict.notes += [f"judgments checked in {label}: {n}" for n in notes]
            finally:
                db.close()
        verdicts.append(verdict)
    return verdicts
