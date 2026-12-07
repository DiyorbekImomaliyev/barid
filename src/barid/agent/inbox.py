"""The inbox: one card per cause, built from the graph by code and read back by one query.

The ambient agent posts a card for every finding that is open or that a recorded judgment is
about; a card already in the inbox is refreshed. Findings that are symptoms of one cause share
a card (:func:`barid.fdd.groups.group_by_cause`): those of one diagnosis on the same place over
the same weeks, or on most of the zones one air unit serves. Such a card is raised for its lead
finding and COVERS the rest; its value counts the same hours once (:func:`cause_value`).
Everything on a card is computed here, once, so the CLI and the browser show the same words
and numbers:

* the title: the place's name as the graph gives it (the rooms a zone serves, by kind and
  number; an air unit with its building) and the rule's short phrase, with no ids;
* the text: a judgment's claim when one explains the finding (``text_source = model``),
  otherwise the code fallback: the rule engine's note for a fault, a sentence for an anomaly;
* the value, headline first: **electricity in kWh**, converted from the meter's thermal kWh by
  :func:`barid.mv.impact.impact`, with money and CO2 beside it. A card built here is an
  ``estimate`` with its method in the note, or ``none`` with one sentence why; never an
  estimate of zero, which would read as a measured zero. An open finding's estimate is stated
  per year, as if it continues. ``measured`` exists only at read time, from an M&V outcome
  with verdict ``verified`` on the approved work order (``queries/catalog/agent_inbox``);
* the work order approval would open, and one sentence on what approving does;
* the rank (:func:`rank_cards`): open findings first, then the ended ones, newest first.

A hotel's inbox is one card per cause (``build_cards(..., by_cause=True)``): every finding gets
a card, and the findings on guest rooms are grouped by rule, episode and what the rooms share
(:mod:`barid.fdd.groups`). Such a card is RAISED_FOR the group's latest finding and COVERS the
rest, so every finding is on exactly one card and every query that follows RAISED_FOR still sees
one finding per card. Its ``where`` adds the rooms: how many, how many still failing, their floors,
a few by name and what they share.

After the cards are posted, memory (:mod:`barid.agent.memory`) records on each open card what
the notes in force say: suppressed, ranked lower, in conflict or due for review, with the notes
the card then shows.

The card is written by ``queries/commands/card_upsert`` and read by ``agent_inbox``, the same
statements the browser runs; :data:`InboxCard` is the Python shape of
``queries/contract/inbox_card.schema.json``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal, NotRequired, TypedDict
from zoneinfo import ZoneInfo

import relate

from barid.agent.memory import refresh
from barid.agent.savings import (
    SCHEDULE_DAY_TYPES,
    STANDBY_FRACTION,
    STANDBY_RANGE,
    EstimateError,
    SavingEstimate,
    estimate,
)
from barid.catalog import Catalog
from barid.fdd.estimate import CHECKED_ROOM_RULES, RECOVERY_HOURS, ROOM_RULES, UNCHECKED_ROOM_REASON
from barid.fdd.groups import CauseGroup, FindingGroup, Symptom, group_by_cause, group_room_findings
from barid.fdd.hotel_cards import after_checkout
from barid.fdd.hotel_rules import UNSOLD_EXHAUST_REPAIR
from barid.fdd.spec import Diagnosis
from barid.mv.impact import MeterKind, impact
from barid.schema import Label, Rel
from barid.store import run, transaction

__all__ = [
    "CARD_STATES",
    "SEVERITY_ORDER",
    "CardDecision",
    "CardDraft",
    "CardEvidence",
    "CardFinding",
    "CardFlags",
    "CardNote",
    "CardSymptom",
    "CardValue",
    "CardWhere",
    "InboxCard",
    "build_cards",
    "cause_value",
    "draft_cards",
    "effect_text",
    "place_name",
    "rank_cards",
    "read_cards",
    "shown_work_order",
]

CARD_STATES = ("new", "suppressed", "approved", "dismissed", "withdrawn", "verified")
SEVERITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1}
"""Higher first; a finding without a rule-derived level ranks after every level."""

MIN_KWH = 1.0
"""Below this much electricity a number would only look like a measured zero; the card says why instead."""

MAX_ZONES = 2_000
"""The most zones a card lists: every zone its findings are on or show in, up to a bound well above
one building's (the hotel tower has 334), so the read stays bounded without cutting a real card."""

_VALUE_QUERY: dict[str, tuple[str, list[str] | None]] = {
    "zone_standby": ("agent_saving_zone_inputs", None),
    **{measure: ("agent_saving_days", day_types) for measure, day_types in SCHEDULE_DAY_TYPES.items()},
}
"""The catalogue read behind each measure's estimate, with the day types the estimator compares."""

_CANDIDATES = f"""
MATCH (f:{Label.FINDING})
WHERE $all OR f.status = 'open'
   OR EXISTS {{ MATCH (:{Label.JUDGMENT})-[:{Rel.ABOUT}]->(f) }}
   OR EXISTS {{ MATCH (:{Label.INBOX_ITEM})-[:{Rel.RAISED_FOR}]->(f) }}
OPTIONAL MATCH (f)-[:{Rel.DETECTED_BY}]->(r:{Label.RULE})
OPTIONAL MATCH (f)-[:{Rel.ON}]->(u)
OPTIONAL MATCH (f)-[:{Rel.ON_METER}]->(m:{Label.METER})
RETURN f.id AS id,
       f:{Label.ANOMALY} AS anomaly,
       f:{Label.DATA_GAP} AS gap,
       f.status AS status,
       f.note AS note,
       f.reason AS gap_reason,
       f.severity_level AS severity,
       toString(coalesce(f.detected_at, f.first_seen, f.`from`)) AS detected,
       toString(coalesce(f.last_seen, f.`to`, f.first_seen, f.`from`)) AS last_seen,
       f.day AS day,
       f.residual_kwh AS residual_kwh,
       r.id AS rule,
       r.title AS rule_title,
       r.phrase AS phrase,
       r.causes AS causes,
       r.repairs AS repairs,
       r.thresholds AS thresholds,
       r.diagnosis AS diagnosis,
       coalesce(r.safety_floor, false) AS safety_floor,
       toString(coalesce(f.first_seen, f.`from`)) AS first_seen,
       f.unscheduled_cooling_kwh AS cooling_kwh,
       f.unscheduled_cooling_hours AS cooling_hours,
       f.unscheduled_cooling_meter AS cooling_meter,
       f.unscheduled_cooling_share AS cooling_share,
       f.fan_coil_cooling_kwh AS fan_coil_kwh,
       f.fan_coil_hours AS fan_coil_hours,
       f.fan_coil_avoidable_kwh AS avoidable_kwh,
       f.fan_coil_avoidable_low_kwh AS avoidable_low,
       f.fan_coil_avoidable_high_kwh AS avoidable_high,
       f.fan_coil_spells AS spells,
       f.fan_coil_spells_compared AS spells_compared,
       f.fan_coil_peers AS peers,
       f.fan_coil_peers_alike AS peers_alike,
       f.fan_coil_calibration AS calibration,
       f.fan_coil_calibration_meter AS calibration_meter,
       f.estimate_kwh AS screening_kwh,
       f.estimate_low_kwh AS screening_low,
       f.estimate_high_kwh AS screening_high,
       f.estimate_meter AS screening_meter,
       f.estimate_method AS screening_method,
       u.id AS on_id,
       u:{Label.ZONE} AS on_zone,
       coalesce(u.primary_label, head(labels(u))) AS on_kind,
       u.name AS on_name,
       COLLECT {{
         MATCH (u)-[:{Rel.HAS_ROOM}]->(room:{Label.ROOM})
         RETURN {{name: room.name, use: room.use}} ORDER BY room.id LIMIT 50 }} AS rooms,
       COLLECT {{
         MATCH (u)-[:{Rel.POINT_OF}]->(e)
         RETURN {{id: e.id, kind: coalesce(e.primary_label, head(labels(e))), name: e.name}}
         ORDER BY e.id LIMIT 1 }} AS point_of,
       m.id AS meter,
       m.kind AS meter_kind,
       COLLECT {{
         MATCH (m)-[:{Rel.METERS}]->(x)
         RETURN {{id: x.id, kind: coalesce(x.primary_label, head(labels(x))), name: x.name}}
         ORDER BY x.id LIMIT 1 }} AS metered,
       COLLECT {{
         MATCH (f)-[:{Rel.SYMPTOM_IN}]->(z:{Label.ZONE})
         RETURN z.id ORDER BY z.id LIMIT {MAX_ZONES} }} AS zones,
       COLLECT {{ MATCH (u)<-[:{Rel.METERS}]-(seen:{Label.METER}) RETURN seen.id LIMIT 1 }}
       + COLLECT {{
         MATCH (u)<-[:{Rel.SERVES}]-()<-[:{Rel.METERS}]-(seen:{Label.METER}) RETURN seen.id LIMIT 1 }}
       + COLLECT {{
         MATCH (u)<-[:{Rel.SERVES}]-()<-[:{Rel.FEEDS}]-()<-[:{Rel.METERS}]-(seen:{Label.METER})
         RETURN seen.id LIMIT 1 }}
       + COLLECT {{
         MATCH (u)-[:{Rel.SERVES_BUILDING}]->()<-[:{Rel.METERS}]-(seen:{Label.METER})
         RETURN seen.id LIMIT 1 }} AS seen_by,
       COLLECT {{
         MATCH (f)-[:{Rel.ON}|{Rel.SYMPTOM_IN}]->(:{Label.ZONE})<-[:{Rel.HAS_ZONE}]-(:{Label.FLOOR})
               <-[:{Rel.HAS_FLOOR}]-(b:{Label.BUILDING})
         RETURN DISTINCT b.id AS b ORDER BY b LIMIT 5 }} +
       COLLECT {{
         MATCH (f)-[:{Rel.ON}]->(:{Label.AHU})-[:{Rel.FEEDS}]->()-[:{Rel.SERVES}]->(:{Label.ZONE})
               <-[:{Rel.HAS_ZONE}]-(:{Label.FLOOR})<-[:{Rel.HAS_FLOOR}]-(b:{Label.BUILDING})
         RETURN DISTINCT b.id AS b ORDER BY b LIMIT 5 }} +
       COLLECT {{
         MATCH (f)-[:{Rel.ON}]->()-[:{Rel.SERVES_BUILDING}]->(b:{Label.BUILDING}) RETURN b.id LIMIT 5 }} +
       COLLECT {{
         MATCH (f)-[:{Rel.ON_METER}]->()-[:{Rel.METERS}]->(b:{Label.BUILDING}) RETURN b.id LIMIT 5 }} +
       COLLECT {{
         MATCH (f)-[:{Rel.ON_METER}]->()-[:{Rel.METERS}]->(:{Label.AHU})-[:{Rel.FEEDS}]->()-[:{Rel.SERVES}]->
               (:{Label.ZONE})<-[:{Rel.HAS_ZONE}]-(:{Label.FLOOR})<-[:{Rel.HAS_FLOOR}]-(b:{Label.BUILDING})
         RETURN DISTINCT b.id AS b ORDER BY b LIMIT 5 }}
         AS buildings,
       COLLECT {{
         MATCH (j:{Label.JUDGMENT})-[:{Rel.ABOUT}]->(f)
         OPTIONAL MATCH (j)-[:{Rel.RECOMMENDS}]->(i:{Label.INTERVENTION})
         RETURN {{id: j.id, claim: j.claim, action: coalesce(j.recommended_action, i.action),
                 work_order: i.id, status: i.status}}
         ORDER BY i IS NULL, j.created_at DESC, j.id LIMIT 1 }} AS judgments
ORDER BY id
LIMIT $limit
"""
"""Findings that get a card (with ``$all``, every finding), with what code needs to render it.

A finding is on one entity."""

_METER_YEAR = f"""
MATCH (:{Label.METER} {{id: $meter}})-[:{Rel.HAS_DAY}]->(d:{Label.DAY_PROFILE})
WHERE d.day >= date($since) AND d.day <= date($until)
RETURN sum(d.kwh) AS year, sum(CASE WHEN d.day >= date($first) THEN d.kwh ELSE 0.0 END) AS span,
       count(d) AS days
LIMIT 1
"""
"""A meter's daily use over the year to a finding's last day, and over the finding's own days."""

_SITES = f"""
MATCH (b:{Label.BUILDING})-[:{Rel.LOCATED_AT}]->(s:{Label.SITE})
RETURN b.id AS building, b.name AS name, s.id AS site, s.simulated AS simulated, s.tz AS tz
ORDER BY building
LIMIT 1000
"""

MAX_CARDS = 5_000
"""More findings than this to card at once means a detector misfired; the build stops."""


class CardFinding(TypedDict):
    id: str
    kind: Literal["fault", "anomaly", "data_gap"]
    status: str
    rule: str | None
    rule_title: str | None
    severity: str | None
    safety_floor: bool
    first_seen: str | None
    last_seen: str | None


class CardWhere(TypedDict):
    place: str | None
    site: str | None
    building: str | None
    zone: str | None
    unit: str | None
    meter: str | None
    zones: list[str]
    rooms: NotRequired[int]
    """The keys from here on come only on a card that groups guest rooms (a hotel's, one per cause)."""
    rooms_open: NotRequired[int]
    floors: NotRequired[list[str]]
    room_names: NotRequired[list[str]]
    shared: NotRequired[list[str]]


class CardSymptom(TypedDict):
    """One rule among a card's findings: a symptom of the card's cause."""

    rule: str
    phrase: str | None
    first_seen: str | None
    last_seen: str | None
    findings: int
    open: int


class CardValue(TypedDict):
    what: Literal["saving", "excess"]
    basis: Literal["measured", "estimate", "none"]
    kwh: float | None
    low: float | None
    high: float | None
    qar: float | None
    tco2: float | None
    period: str | None
    simulated: bool
    source: str | None
    verdict: str | None
    note: str | None


class CardDecision(TypedDict):
    id: str
    kind: Literal["approve", "dismiss", "withdraw"]
    role: str
    at: str
    command_id: str
    card: str
    reason: str | None
    reason_code: str | None
    work_order: str | None
    supersedes: str | None


class CardFlags(TypedDict):
    suppressed_by: str | None
    rank_lowered_by: str | None
    conflict: bool
    review_due: bool


class CardNote(TypedDict):
    id: str
    kind: str
    text: str
    by_role: str
    scope: str
    about: str
    recorded_at: str
    valid_to: str | None
    review_at: str | None
    closed_reason: str | None


class CardEvidence(TypedDict):
    fact: Literal["finding", "reason", "value"]
    query: str
    params: dict[str, Any]


class InboxCard(TypedDict):
    """One row of ``agent_inbox``: ``queries/contract/inbox_card.schema.json``."""

    id: str
    state: str
    rank: int
    title: str
    summary: str
    recommended_action: str
    text_source: Literal["model", "fallback"]
    judgment: str | None
    work_order: str
    work_order_shown: NotRequired[str]
    """The same work order as a person reads it (:func:`shown_work_order`); the read always returns it."""
    effect_text: str
    opened_at: str
    updated_at: str | None
    finding: CardFinding
    where: CardWhere
    symptoms: NotRequired[list[CardSymptom]]
    """Added after version 1 of the contract; the read always returns it."""
    value: CardValue
    decision: CardDecision | None
    flags: CardFlags
    notes: list[CardNote]
    cost_usd: float | None
    evidence: list[CardEvidence]


@dataclass(frozen=True, slots=True)
class _Value:
    what: Literal["saving", "excess"]
    basis: Literal["estimate", "none"]
    kwh: float | None = None
    low: float | None = None
    high: float | None = None
    qar: float | None = None
    tco2: float | None = None
    period: str | None = None
    source: str | None = None
    note: str | None = None
    query: str | None = None
    day_types: list[str] | None = None
    per_year: bool = False
    """The kWh is a year's worth: what an open finding costs if it continues."""


def _none(reason: str) -> _Value:
    return _Value(what="saving", basis="none", note=reason)


@dataclass(frozen=True, slots=True)
class _Place:
    site: str | None
    building: str | None
    name: str | None
    simulated: bool
    tz: str


@dataclass(frozen=True, slots=True)
class CardDraft:
    """A card as code renders it, before it is ranked and written."""

    finding: str
    status: str
    safety_floor: bool
    opened_at: str
    last_seen: str
    judgment: str | None
    title: str
    place: str | None
    summary: str
    recommended_action: str
    work_order: str
    effect_text: str
    severity: str | None
    site: str | None
    building: str | None
    zone: str | None
    unit: str | None
    meter: str | None
    zones: list[str]
    simulated: bool
    value: _Value
    card: str | None = None
    """The card's id when it is not ``C-<finding>``: a grouped card is named after its first finding."""
    covers: tuple[str, ...] = ()
    """The other findings a grouped card stands for; ``finding`` is the one it is raised for."""
    rooms: int | None = None
    """Guest rooms on a grouped card; None on a card about one finding that is not a room's."""
    rooms_open: int | None = None
    floors: list[str] | None = None
    room_names: list[str] | None = None
    shared: list[str] | None = None
    """What the rooms share that the card is about (floors, building, riser, fresh-air unit)."""
    opens: bool = True
    """Approval opens the work order (a new or a proposed one) rather than joining an open one."""
    metered: bool = True
    """A meter sees the place (its own or its serving unit's); a guest room is seen by none."""

    @property
    def card_id(self) -> str:
        return self.card or f"C-{self.finding}"

    @property
    def level(self) -> int:
        return SEVERITY_ORDER.get(self.severity or "", 0)

    @property
    def kwh_a_year(self) -> float | None:
        return self.value.kwh if self.value.per_year else None

    def params(self, rank: int) -> dict[str, Any]:
        """The parameters of ``card_upsert``."""
        v = self.value
        return {
            "card": self.card_id,
            "covers": list(self.covers),
            "rooms": self.rooms,
            "rooms_open": self.rooms_open,
            "floors": self.floors,
            "room_names": self.room_names,
            "shared": self.shared,
            "finding": self.finding,
            "opened_at": self.opened_at,
            "rank": rank,
            "judgment": self.judgment,
            "title": self.title,
            "place": self.place,
            "summary": self.summary,
            "recommended_action": self.recommended_action,
            "work_order": self.work_order,
            "work_order_shown": shown_work_order(self.work_order),
            "effect_text": self.effect_text,
            "severity": self.severity,
            "site": self.site,
            "building": self.building,
            "zone": self.zone,
            "unit": self.unit,
            "meter": self.meter,
            "zones": self.zones,
            "simulated": self.simulated,
            "metered": self.metered,
            "value_what": v.what,
            "value_basis": v.basis,
            "value_kwh": v.kwh,
            "value_low": v.low,
            "value_high": v.high,
            "value_qar": v.qar,
            "value_tco2": v.tco2,
            "value_period": v.period,
            "value_source": v.source,
            "value_note": v.note,
            "value_query": v.query,
            "value_day_types": v.day_types,
        }


SHOWN_PREFIX = "WO-"
"""The one prefix a person sees on a work order."""
_STORED_PREFIXES = ("INT-", SHOWN_PREFIX)


def shown_work_order(work_order: str) -> str:
    """A work order as a person reads it: every one shows the prefix WO-.

    An intervention the agent proposed keeps its stored id (``INT-`` and its judgment's hex), since
    recorded sessions and the committed ledger name it; only what is printed changes. A card's own
    new work order is already ``WO-``. An id with neither prefix (a scenario's own) is shown as it is.
    """
    for prefix in _STORED_PREFIXES:
        if work_order.startswith(prefix):
            return SHOWN_PREFIX + work_order.removeprefix(prefix)
    return work_order


def effect_text(
    work_order: str, action: str | None = None, *, sized: bool, opens: bool = True, metered: bool = True
) -> str:
    """One sentence, at most 20 words, on what approving does, the same on every surface.

    It names the work order the approval authorises (the card's, unless the command names
    another) and whether approval opens it (a new or a proposed one) or adds the card to one
    already open. The action is not repeated: the card shows it as its recommended action, and
    ``action`` is accepted only so that callers rendering a command's effect may pass it. That
    Barid never touches equipment is said once by the page, not on every card. Where no meter
    sees the place (``metered`` false: a guest room), Barid can only watch whether the finding
    stops, and the sentence says so instead of promising a measurement. The work order is named
    as a person reads it (:func:`shown_work_order`).
    """
    work_order = shown_work_order(work_order)
    if not metered:
        watch = "Barid watches whether the finding stops, as no meter sees it."
        if opens:
            return f"If you approve, work order {work_order} opens and {watch}"
        return f"If you approve, this card joins work order {work_order}; {watch}"
    measuring = "the saving" if sized else "the effect on the meter"
    if opens:
        return f"If you approve, work order {work_order} opens and Barid starts measuring {measuring}."
    return (
        f"If you approve, this card joins open work order {work_order}; Barid measures {measuring} with it."
    )


def rank_cards(drafts: Sequence[CardDraft], *, safety_first: bool = False) -> list[CardDraft]:
    """The inbox order: open findings first, then the ended ones, newest first.

    Open findings go by kWh a year (unsized last), then severity, then (on a card that groups
    rooms) how many of its rooms are still failing, then the newest. A safety-floor
    finding is then lifted just above the first open finding of a non-safety rule with a lower
    severity, if one would rank above it; the others keep their order. With ``safety_first`` (a
    hotel, whose guest-room safety floors carry no kWh to rank by) every open safety-floor card
    comes before every open waste card. Ended findings follow by when they were last seen,
    newest first.
    """
    by_value = sorted(
        (d for d in drafts if d.status == "open"),
        key=lambda d: (
            safety_first and not d.safety_floor,
            d.kwh_a_year is None,
            -(d.kwh_a_year or 0.0),
            -d.level,
            -(d.rooms_open or 0),
            -_instant(d.last_seen).timestamp(),
            d.finding,
        ),
    )
    ranked: list[CardDraft] = []
    for draft in by_value:
        below = (
            i
            for i, d in enumerate(ranked)
            if draft.safety_floor and not d.safety_floor and d.level < draft.level
        )
        ranked.insert(next(below, len(ranked)), draft)
    ended = sorted(
        (d for d in drafts if d.status != "open"),
        key=lambda d: (-_instant(d.last_seen).timestamp(), d.finding),
    )
    return [*ranked, *ended]


def draft_cards(db: relate.Connection, catalog: Catalog, *, by_cause: bool = False) -> list[CardDraft]:
    """Render the card of every cause that gets one, in rank order.

    Findings that are symptoms of one cause share a card (:func:`barid.fdd.groups.group_by_cause`).
    ``by_cause`` is a hotel's inbox: every finding gets a card, and the findings on guest rooms
    share one card per rule, episode and shared cause (:func:`barid.fdd.groups.group_room_findings`).
    """
    rows = db.execute(_CANDIDATES, {"limit": MAX_CARDS + 1, "all": by_cause}).fetchall()
    if len(rows) > MAX_CARDS:
        msg = f"more than {MAX_CARDS} findings to card; check the detectors before building the inbox"
        raise RuntimeError(msg)
    places = _places(db)
    by_id = {str(row["id"]): dict(row) for row in rows}
    drafts: list[CardDraft] = []
    if by_cause:
        rooms = group_room_findings(db, catalog)
        drafts += [_room_draft(db, group, [by_id[f.id] for f in group.findings], places) for group in rooms]
        in_rooms = {f.id for group in rooms for f in group.findings}
        by_id = {finding: row for finding, row in by_id.items() if finding not in in_rooms}
    symptoms = [s for s in map(_symptom, by_id.values()) if s is not None]
    causes = [g for g in group_by_cause(db, catalog, symptoms) if len(g.findings) > 1]
    grouped = {f.id for group in causes for f in group.findings}
    drafts += [_draft(db, catalog, row, places) for finding, row in by_id.items() if finding not in grouped]
    drafts += [_cause_draft(db, catalog, group, by_id, places) for group in causes]
    drafts = [replace(d, value=shown_range(d.value)) for d in drafts]
    return rank_cards(drafts, safety_first=by_cause)


def _symptom(row: Mapping[str, Any]) -> Symptom | None:
    """A fault on a place, as :func:`group_by_cause` reads it; None for any other finding."""
    if (
        row["anomaly"]
        or row["gap"]
        or row["rule"] is None
        or row["on_id"] is None
        or row["first_seen"] is None
    ):
        return None
    return Symptom(
        id=str(row["id"]),
        rule=str(row["rule"]),
        diagnosis=None if row["diagnosis"] is None else str(row["diagnosis"]),
        status=str(row["status"]),
        safety_floor=bool(row["safety_floor"]),
        first_seen=_instant(str(row["first_seen"])),
        last_seen=_instant(str(row["last_seen"])),
        on=str(row["on_id"]),
        zone=bool(row["on_zone"]),
    )


def build_cards(
    db: relate.Connection, catalog: Catalog, *, at: dt.datetime | None = None, by_cause: bool = False
) -> list[str]:
    """Post or refresh every card, then record memory's verdict on them as of ``at`` (default now).

    Both happen in one transaction; returns the card ids in rank order. ``by_cause`` is as in
    :func:`draft_cards`.
    """
    drafts = draft_cards(db, catalog, by_cause=by_cause)
    statement = catalog.get("card_upsert").statement
    with transaction(db):
        for rank, draft in enumerate(drafts, start=1):
            db.execute(statement, draft.params(rank)).consume()
        refresh(db, catalog, at=at or dt.datetime.now(dt.UTC))
    return [d.card_id for d in drafts]


def read_cards(
    db: relate.Connection, catalog: Catalog, *, building: str | None = None, limit: int = 500
) -> list[InboxCard]:
    """The inbox as ``agent_inbox`` returns it, one card per row."""
    rows = run(db, catalog.get("agent_inbox"), {"building": building, "limit": limit})
    return [_card(dict(row)) for row in rows]


def _card(row: dict[str, Any]) -> InboxCard:
    """A row is already the card; this only gives it its type."""
    return InboxCard(**row)


def _places(db: relate.Connection) -> dict[str | None, _Place]:
    """Building id -> its site; the key None is the store's only site, if it has one."""
    rows = [dict(r) for r in db.execute(_SITES).fetchall()]
    places: dict[str | None, _Place] = {
        str(r["building"]): _Place(
            site=str(r["site"]),
            building=str(r["building"]),
            name=None if r["name"] is None else str(r["name"]),
            simulated=bool(r["simulated"]),
            tz=str(r["tz"] or "UTC"),
        )
        for r in rows
    }
    sites = {(p.site, p.simulated, p.tz) for p in places.values()}
    if len(sites) == 1:
        site, simulated, tz = sites.pop()
        places[None] = _Place(site=site, building=None, name=None, simulated=simulated, tz=tz)
    return places


def _draft(
    db: relate.Connection, catalog: Catalog, row: dict[str, Any], places: dict[str | None, _Place]
) -> CardDraft:
    finding = str(row["id"])
    buildings = sorted({str(b) for b in row["buildings"]})
    place = places.get(buildings[0] if buildings else None) or places.get(None)
    simulated = bool(place and place.simulated)
    judgment: dict[str, Any] | None = row["judgments"][0] if row["judgments"] else None
    on_id = None if row["on_id"] is None else str(row["on_id"])
    zone = on_id if row["on_zone"] else None
    unit = on_id if on_id is not None and not row["on_zone"] else None
    meter = None if row["meter"] is None else str(row["meter"])
    where_name = (place.name if place and place.name else None) or (place.building if place else None)
    named = _place_of(row, where_name)

    if row["anomaly"]:
        value = _anomaly_value(row, meter)
        day = str(row["day"])
        what = "cooling" if row["meter_kind"] == MeterKind.CHILLED_WATER else "electricity"
        residual = float(row["residual_kwh"])
        more = "more" if residual > 0 else "less"
        title = (
            f"{named} used {'extra' if residual > 0 else 'less'} {what} on {row['day'].day} {row['day']:%b}"
        )
        fallback = (
            f"Meter {meter} recorded {abs(residual):,.0f} {_unit(row['meter_kind'])} {more} than "
            f"the expected use on {day}, and nothing in the graph explains it yet."
        )
        fallback_action = (
            f"Check what ran in {where_name or 'the building'} on {day}; if the use was expected, say so."
        )
        tz = place.tz if place else "UTC"
        opened = dt.datetime.combine(row["day"], dt.time(), ZoneInfo(tz)).isoformat()
    elif row["gap"]:
        value = _none("A data gap has no energy value: no rule could judge what the data did not say.")
        title = f"No data from {named}"
        fallback = str(row["gap_reason"])
        fallback_action = f"Restore the data feed of {named}."
        opened = _detected(row)
    else:
        value = _fault_value(db, catalog, row)
        title = f"{named} {row['phrase']}" if row["phrase"] else f"{named}: {row['rule_title'] or 'fault'}"
        fallback = str(row["note"]) if row["note"] else title
        fallback_action = rule_action(row, named, _NOUNS.get(str(row["on_kind"]), "the unit"))
        opened = _detected(row)

    proposal = judgment["work_order"] if judgment else None
    work_order = str(proposal) if proposal else "WO-" + hashlib.sha256(finding.encode()).hexdigest()[:12]
    action = fallback_action
    opens = judgment is None or judgment["status"] in (None, "proposed")
    metered = bool(meter or row["screening_meter"] or row["cooling_meter"] or row["seen_by"])
    return CardDraft(
        finding=finding,
        status=str(row["status"]),
        safety_floor=bool(row["safety_floor"]),
        opened_at=opened,
        last_seen=str(row["last_seen"]) if row["last_seen"] else opened,
        judgment=str(judgment["id"]) if judgment else None,
        title=title,
        place=named,
        summary=str(judgment["claim"]) if judgment else fallback,
        recommended_action=str(action),
        work_order=work_order,
        effect_text=effect_text(work_order, sized=bool(value.kwh), opens=opens, metered=metered),
        severity=None if row["severity"] is None else str(row["severity"]),
        site=place.site if place else None,
        building=buildings[0] if buildings else None,
        zone=zone,
        unit=unit,
        meter=meter,
        zones=[str(z) for z in row["zones"]],
        simulated=simulated,
        value=value,
        opens=opens,
        metered=metered,
    )


_NOUNS: dict[str, str] = {
    Label.ZONE: "the zone",
    Label.ETS: "the station",
    Label.METER: "the meter",
    Label.COOLING_PLANT: "the plant",
    Label.BUILDING: "the building",
}
"""What a card's other repairs call the place its first repair named; any other kind is "the unit"."""

ALTERNATIVES = 2
"""Repairs a card offers after the most likely one."""


def rule_action(row: Mapping[str, Any], place: str, noun: str) -> str:
    """A finding's action: its rule's most likely repair on ``place``, then the next ones on ``noun``.

    "Restore the weekend schedule on Administration air unit 1; if that is not it: load the holiday
    calendar into the controller of the unit, or release the manual override on the unit." A rule
    that names no repair is checked for its causes instead. A guest-room setback rule adds the
    limits its thresholds set while a room is set back (:func:`setback_limits`).
    """
    repairs = [str(r) for r in (row["repairs"] or [])]
    if repairs:
        first = repairs[0].replace("{place}", place)
        others = [_lowered(r.replace("{place}", noun)) for r in repairs[1 : 1 + ALTERNATIVES]]
        action = first + (f"; if that is not it: {', or '.join(others)}." if others else ".")
    else:
        causes = [str(c) for c in (row["causes"] or [])][:3]
        action = f"Check {place}" + (f"; the likely causes are {'; '.join(causes)}." if causes else ".")
    limits = setback_limits(row) if row["diagnosis"] == Diagnosis.SETBACK else None
    return f"{action} {limits}" if limits else action


def setback_limits(row: Mapping[str, Any]) -> str | None:
    """The humidity limit and recovery time a set-back guest room must keep, from its rule's thresholds."""
    thresholds = json.loads(str(row["thresholds"])) if row["thresholds"] else {}
    room = thresholds.get("guest_room") or {}
    if "humidity_alarm_pct" not in room or "pre_arrival_min" not in room:
        return None
    return (
        f"Set back, a room must stay below {room['humidity_alarm_pct']:g} % humidity and be back at its "
        f"set point within the {room['pre_arrival_min']} minutes before a guest arrives."
    )


def _lowered(text: str) -> str:
    return text[:1].lower() + text[1:]


GUEST_ROOM_VALUE = (
    "No meter sees a guest room: a riser meter carries a whole stack of rooms, and a room fault can "
    "move cooling between the risers and the fresh-air unit, so a share of either would mislead."
)
"""Why a guest-room card has no kWh (:mod:`barid.fdd.estimate` says the same of its findings)."""

ROOM_NAMES = 5
"""Rooms a grouped card names as examples; the rest are a count and its edges."""


def _room_draft(
    db: relate.Connection,
    group: FindingGroup,
    rows: Sequence[dict[str, Any]],
    places: dict[str | None, _Place],
) -> CardDraft:
    """The card of a group of guest-room findings: about what the rooms share, or about the rooms.

    It is raised for the finding seen last, so it is open while any of them is, and named after
    the first, which stays first while the episode grows. No meter sees a room, so its value is an
    engineering estimate from its fan coils where the repair stops cooling (:func:`_room_value`).
    """
    by_id = {str(r["id"]): r for r in rows}
    lead = by_id[group.lead.id]
    buildings = sorted({str(b) for r in rows for b in r["buildings"]})
    place = places.get(buildings[0] if buildings else None) or places.get(None)
    rooms, still = group.rooms(), group.rooms(open_only=True)
    names = list(dict.fromkeys([f.room for f in still] + [f.room for f in rooms]))
    phrase = lead["phrase"] or lead["rule_title"] or "fault"
    shared = group.shared
    where = shared.name if shared else _rooms_name([f.room for f in rooms]) or "Guest rooms"
    count = f"{len(rooms)} room{'s' if len(rooms) != 1 else ''}"
    title = f"{where}: {count} {phrase}" if shared else f"{where} {phrase}"
    opened = _detected(min(rows, key=lambda r: (_instant(_detected(r)), str(r["id"]))))
    span = f"from {_date(group.first.first_seen)} to {_date(group.lead.last_seen)}"
    running = f", {len(still)} of them within the last week of data" if still else ""
    noun = "the rooms" if len(rooms) > 1 else "the room"
    if shared:
        among = _among(shared.kind, shared.name)
        summary = (
            f"{len(rooms)} of the {shared.judged} guest rooms the rule judges {among} showed it {span}"
            f"{running}. So many rooms failing together points to what they share, not to each room."
        )
        action = rule_action(lead, f"the rooms {among}", noun)
    else:
        shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
        summary = (
            f"{shown} showed it {span}{running}."
            if len(rooms) > 1
            else f"{names[0]} showed it {span}{running}."
        )
        named = where if not where[:1].isdigit() else f"the {where}"
        humid = lead["diagnosis"] == Diagnosis.HUMIDITY
        unsold = after_checkout(db, [f.id for f in group.findings]) if humid else None
        if unsold is not None and unsold.most:
            summary += (
                f" {unsold.after_checkout} of its {unsold.findings} findings began in an unsold room the "
                "night after a check-out. The likely cause is the bathroom exhaust drawing humid outdoor "
                "air into a room whose fresh air is shut while it is unsold."
            )
            repairs = [
                UNSOLD_EXHAUST_REPAIR,
                *(r for r in lead["repairs"] or [] if r != UNSOLD_EXHAUST_REPAIR),
            ]
            action = rule_action({**lead, "repairs": repairs}, named, noun)
        else:
            if len(rooms) > 1:
                summary += " Nothing the rooms share explains them, so each is checked on its own."
            action = rule_action(lead, named, noun)
    work_order = "WO-" + hashlib.sha256(group.first.id.encode()).hexdigest()[:12]
    severities = [str(r["severity"]) for r in rows if r["severity"] is not None]
    value = _room_value(db, group, rows, lead, building=buildings[0] if buildings else None)
    return CardDraft(
        finding=group.lead.id,
        status=str(lead["status"]),
        safety_floor=bool(lead["safety_floor"]),
        opened_at=opened,
        last_seen=str(lead["last_seen"]),
        judgment=None,
        title=title,
        place=where,
        summary=summary,
        recommended_action=action,
        work_order=work_order,
        effect_text=effect_text(work_order, sized=bool(value.kwh), metered=False),
        severity=max(severities, key=lambda s: SEVERITY_ORDER.get(s, 0)) if severities else None,
        site=place.site if place else None,
        building=buildings[0] if buildings else None,
        zone=rooms[0].zone if len(rooms) == 1 else None,
        unit=None,
        meter=None,
        zones=list(dict.fromkeys([f.zone for f in still] + [f.zone for f in rooms])),
        simulated=bool(place and place.simulated),
        value=value,
        card=f"C-{group.first.id}",
        covers=tuple(sorted(f.id for f in group.findings if f.id != group.lead.id)),
        rooms=len(rooms),
        rooms_open=len(still),
        floors=group.floors,
        room_names=names[:ROOM_NAMES],
        shared=list(shared.ids) if shared else [],
        metered=False,
    )


HUMID_VALUE = (
    "Fixing it costs cooling rather than saving it: an empty room is dried by running its fan coil. "
    "The card is about the room's air, not its energy."
)
"""Why a humid room's card states no saving."""

_BUILDING_METER = f"""
MATCH (m:{Label.METER})-[:{Rel.METERS}]->(:{Label.BUILDING} {{id: $building}})
WHERE m.unit = 'kWh_th'
RETURN m.id AS meter ORDER BY meter LIMIT 1
"""


def _room_value(
    db: relate.Connection,
    group: FindingGroup,
    rows: Sequence[dict[str, Any]],
    lead: Mapping[str, Any],
    *,
    building: str | None,
) -> _Value:
    """A guest-room card's saving, by engineering estimate from its fan coils against peer rooms.

    No meter sees a guest room. For a rule whose repair stops cooling, the fault detector set each
    finding against rooms whose control worked over the same hours (:mod:`barid.fdd.estimate`):
    the cooling it used beyond theirs, recovery hours included, calibrated to the riser meter. The
    card sums it over its findings, rooms being separate, and converts it to plant electricity as
    the campus converts cooling. Only a rule whose estimate held against the simulated hotel's
    truth carries a number (:data:`barid.fdd.estimate.CHECKED_ROOM_RULES`). An open card's episode
    is carried to a year by the building's chilled-water meter; an ended one covers its episode.
    A humid room states none: drying it costs cooling.
    """
    rule = str(lead["rule"])
    if rule not in ROOM_RULES:
        return _none(HUMID_VALUE if lead["diagnosis"] == Diagnosis.HUMIDITY else GUEST_ROOM_VALUE)
    if rule not in CHECKED_ROOM_RULES:
        reason = UNCHECKED_ROOM_REASON.get(rule, "no peer comparison holds for it")
        return _none(
            f"No saving estimated: {reason}. Checked against the simulated hotel, this rule's estimate "
            "did not hold, so its cards state no number."
        )
    sized = [r for r in rows if r["avoidable_kwh"] is not None]
    if not sized:
        return _none(
            f"{GUEST_ROOM_VALUE} Nor were there enough rooms in the same state over the same hours to "
            "compare it with."
        )
    cooling = sum(float(r["avoidable_kwh"]) for r in sized)
    kind = MeterKind.CHILLED_WATER
    elec = impact(cooling, kind)
    if elec.saved_kwh_elec < MIN_KWH:
        return _none(
            "Against rooms whose control worked over the same hours its fan coils used no more cooling, "
            "so there is no saving to state."
        )
    first, last = group.first.first_seen, max(f.last_seen for f in group.findings)
    kwh = round(elec.saved_kwh_elec, 1)
    qar, tco2 = _beside(kwh)
    value = _Value(
        what="saving",
        basis="estimate",
        kwh=kwh,
        low=_elec(sum(float(r["avoidable_low"] or 0.0) for r in sized), kind),
        high=_elec(sum(float(r["avoidable_high"] or 0.0) for r in sized), kind),
        qar=qar,
        tco2=tco2,
        period=f"the episode, {_date(first)} to {_date(last)}",
        source=None,
        note=_peer_note(rule, rows, sized, cooling),
    )
    if not any(f.status == "open" for f in group.findings):
        return value
    meter = None
    if building is not None:
        found = db.execute(_BUILDING_METER, {"building": building}).fetchall()
        meter = str(found[0]["meter"]) if found else None
    span = {"first_seen": first.isoformat(), "last_seen": last.isoformat()}
    return _per_year(db, value, meter, span)


_PEER_STATE: Mapping[str, tuple[str, str, str]] = {
    "guest_room_rented_setback": (
        "Each time a guest was out",
        "whose guest was out over the same hours and whose setback worked",
        "after the guest came back, while a set-back room cools down again",
    ),
    "guest_room_unrented_setback": (
        "Each time the room stood unsold and empty",
        "that stood unsold and empty over the same hours and were set back",
        "after it, while a set-back room cools down again",
    ),
    "guest_room_door_open_cooling": (
        "Each time the balcony door stood open",
        "whose door stood open over the same hours and whose interlock stopped the fan coil",
        "after it closed, while such a room cools down again",
    ),
}
"""How a card words a room rule's peer comparison: the spell, the peers' state, the hours after."""


def _peer_note(
    rule: str, rows: Sequence[Mapping[str, Any]], sized: Sequence[Mapping[str, Any]], cooling: float
) -> str:
    """How a guest-room card's number was made, in plain words."""
    spell, state, after = _PEER_STATE[rule]
    alike = (
        "on the same side of the tower (any room type, per kW of rating)"
        if any(r["peers_alike"] == "same side" for r in sized)
        else "of the same type on the same side of the tower"
    )
    peers = sorted(int(r["peers"] or 0) for r in sized)
    calibrated = sorted(
        {(str(r["calibration_meter"]), float(r["calibration"])) for r in sized if r["calibration"]}
    )
    if not calibrated:
        scaled = "not calibrated, as no meter sees only these fan coils"
    elif len(calibrated) == 1:
        meter, factor = calibrated[0]
        scaled = f"scaled by {factor:.2f} so the rooms on its riser add up to what {meter} read"
    else:
        factors = list(dict.fromkeys(f"{f:.2f}" for f in sorted(f for _, f in calibrated)))
        scaled = (
            f"scaled by {' to '.join([factors[0], factors[-1]] if len(factors) > 1 else factors)} so each "
            f"riser's rooms add up to what its meter read ({_and([m for m, _ in calibrated])})"
        )
    rooms = {str(r["on_id"]) for r in rows}
    left = len(rooms - {str(r["on_id"]) for r in sized})
    skipped = (
        f" {left} of its {len(rooms)} rooms had too few such rooms to compare and "
        f"{'is' if left == 1 else 'are'} not counted."
        if left
        else ""
    )
    return (
        f"No meter sees a guest room. {spell}, the room is compared with rooms {alike} on other floors "
        f"{state} ({peers[len(peers) // 2]}, the median), through the {RECOVERY_HOURS} hours {after}. "
        f"Its fan coils used about {cooling:,.0f} kWh of cooling more; the range is the middle half of "
        f"the comparisons. Fan-coil cooling is rating times valve position, {scaled}.{skipped} Converted "
        "to plant electricity as the campus converts cooling."
    )


def _among(kind: str, name: str) -> str:
    """Where a shared cause's rooms are, as a phrase after "rooms": "on levels 18-23"."""
    if kind == Label.FLOOR:
        return f"on {name[0].lower()}{name[1:]}"
    if kind == Label.BUILDING:
        return f"in {name}"
    lowered = f"the {name[0].lower()}{name[1:]}"
    return f"on {lowered}" if kind == Label.COLLECTION else f"served by {lowered}"


def _date(at: dt.datetime) -> str:
    return f"{at.day} {at:%b %Y}"


def _hours(n: int, kind: str) -> str:
    """Hours of a kind, the noun agreeing with the number: "1 unscheduled hour", "40 unscheduled hours"."""
    return f"{n} {kind} hour{'' if n == 1 else 's'}"


def _and(parts: Sequence[str]) -> str:
    """Words in a list: "a", "a and b", "a, b and c"."""
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _cause_draft(
    db: relate.Connection,
    catalog: Catalog,
    group: CauseGroup,
    rows: Mapping[str, dict[str, Any]],
    places: dict[str | None, _Place],
) -> CardDraft:
    """The card of a cause with several symptoms: about its place, or about the unit serving its zones.

    Each symptom is first rendered as a card of its own; the cause's card then takes the lead's
    place and status, a safety floor when any symptom's rule is one (so it ranks as it is marked),
    the judgment that explains the most of its symptoms (the lead's first),
    the larger estimate per place (:func:`cause_value`) and a title that leads with its main
    symptom, the one whose estimate is largest (else the lead's).
    """
    own = {f.id: _draft(db, catalog, rows[f.id], places) for f in group.findings}
    phrase = {f.id: str(rows[f.id]["phrase"] or rows[f.id]["rule_title"] or "fault") for f in group.findings}
    lead, first = own[group.lead.id], own[group.first.id]
    value = cause_value(
        [(f, phrase[f.id], own[f.id].value) for f in group.findings],
        lead=lead.value,
        still_open=group.is_open,
        span=f"{_date(group.first.first_seen)} to {_date(max(f.last_seen for f in group.findings))}",
    )
    sized = [f for f in group.findings if own[f.id].value.kwh is not None]
    main = max(sized, key=lambda f: own[f.id].value.kwh or 0.0) if sized else group.lead
    phrases = list(dict.fromkeys([phrase[main.id], *(phrase[f.id] for f in group.findings)]))
    judged = Counter(d.judgment for d in own.values() if d.judgment is not None)
    told = max(judged, key=lambda j: (judged[j], j == lead.judgment)) if judged else None
    voice = next((own[f.id] for f in (group.lead, *group.findings) if own[f.id].judgment == told), None)
    spans = _and(
        [
            f"{p} from {_date(min(f.first_seen for f in fs))} to {_date(max(f.last_seen for f in fs))}"
            for p in phrases
            if (fs := [f for f in group.findings if phrase[f.id] == p])
        ]
    )
    still = [f for f in group.findings if f.status == "open"]
    running = ", still seen in the last week of data" if still else ""
    unit = group.unit
    if unit is not None:
        where = places.get(lead.building) or places.get(None)
        building = (where.name or where.building) if where else None
        name = place_name(Label.AHU, unit.ids[0], building=building)
        zones = group.places
        title = f"{name}: {len(zones)} zones {_and(phrases)}"
        summary = (
            f"{len(zones)} of the {unit.judged} zones {name} serves were {_and(phrases)} over the same "
            f"weeks: {spans}{running}. So many zones failing together points to the unit, not to each zone."
        )
        action = rule_action(rows[main.id], f"the {len(zones)} zones of {name}", "the zones")
    else:
        name = lead.place or lead.title
        zones = list(dict.fromkeys(z for d in own.values() for z in d.zones))
        title = f"{name} {_and(phrases)}"
        summary = (
            f"{name} showed {len(phrases)} symptoms of one cause over the same weeks: {spans}{running}. "
            f"{own[main.id].summary}"
        )
        action = own[main.id].recommended_action
    work_order = voice.work_order if voice else first.work_order
    opens = voice.opens if voice else True
    metered = any(d.metered for d in own.values())
    severities = [d.severity for d in own.values() if d.severity is not None]
    return replace(
        lead,
        safety_floor=any(d.safety_floor for d in own.values()),
        opened_at=min((d.opened_at for d in own.values()), key=_instant),
        judgment=voice.judgment if voice else None,
        title=title,
        place=name,
        summary=voice.summary if voice else summary,
        recommended_action=action,
        work_order=work_order,
        effect_text=effect_text(work_order, sized=bool(value.kwh), opens=opens, metered=metered),
        severity=max(severities, key=lambda s: SEVERITY_ORDER.get(s, 0)) if severities else None,
        zone=None if unit is not None else lead.zone,
        unit=unit.ids[0] if unit is not None else lead.unit,
        zones=zones,
        value=value,
        card=f"C-{group.first.id}",
        covers=tuple(sorted(f.id for f in group.findings if f.id != group.lead.id)),
        opens=opens,
        metered=metered,
    )


def cause_value(
    parts: Sequence[tuple[Symptom, str, _Value]], *, lead: _Value, still_open: bool, span: str
) -> _Value:
    """One value for a cause from its symptoms' own: per place the larger estimate, summed over places.

    Two rules on one place over the same weeks price the same cooling of the same hours (a zone's
    floor-area share of its unit's meter, in the hours no class covered), so adding them would
    count those hours twice: the place counts once, by its larger estimate. Different zones are
    separate floor-area shares of their unit's meter, so the places add up. While the cause is
    open only its open symptoms count, each a year's worth; ``parts`` are (finding, its rule's
    phrase, its own value). With no estimate among them the value is ``lead``'s, which says why.
    """
    counted = [
        part
        for part in parts
        if part[2].basis == "estimate" and part[2].kwh and (part[0].status == "open" or not still_open)
    ]
    if not counted:
        return lead
    best: dict[str, tuple[Symptom, str, _Value]] = {}
    for part in counted:
        place = part[0].on
        if place not in best or (part[2].kwh or 0.0) > (best[place][2].kwh or 0.0):
            best[place] = part
    picks = [v for _, _, v in best.values()]
    if len(counted) == 1:
        return picks[0]
    if len(picks) == 1:
        each = _and([f"{phrase} {v.kwh:,.0f} kWh" for _, phrase, v in counted])
        why = f"Its symptoms price the same hours ({each}), so the card carries the larger, not their sum."
        return replace(picks[0], note=f"{picks[0].note} {why}")

    def total(numbers: Sequence[float | None], digits: int) -> float | None:
        return None if any(n is None for n in numbers) else round(sum(n or 0.0 for n in numbers), digits)

    per_year = all(v.per_year for v in picks)
    kwh = total([v.kwh for v in picks], 1)
    qar, tco2 = _beside(kwh)
    return _Value(
        what="saving",
        basis="estimate",
        kwh=kwh,
        low=total([v.low for v in picks], 1),
        high=total([v.high for v in picks], 1),
        qar=None if any(v.qar is None for v in picks) else qar,
        tco2=None if any(v.tco2 is None for v in picks) else tco2,
        period=(
            f"per year if it continues, at the zones' rate from {span}"
            if per_year
            else f"each zone's own flagged hours, {span}"
        ),
        note=(
            f"The sum over the {len(picks)} zones with an estimate, each zone counted once by the larger "
            "of its symptoms' estimates: zones are separate floor-area shares of their unit's meter, "
            "while two symptoms on one zone price the same hours."
        ),
        per_year=per_year,
    )


# --- Place names: what a facility manager calls the thing, from the graph ----------------------

_NUMBERED = re.compile(r"^(?P<kind>.*?)\s*(?P<number>\d+)$")
_EN_DASH = "\N{EN DASH}"
"""Between the ends of a number range, as typeset: "Classrooms 110\N{EN DASH}112"."""
_UNIT_NAMES: dict[str, str] = {
    Label.AHU: "air unit",
    Label.FCU: "fan-coil unit",
    Label.MAU: "fresh-air unit",
    Label.VAV: "VAV box",
    Label.ETS: "cooling station",
    Label.CHILLER: "chiller",
    Label.THERMAL_STORAGE: "cooling storage",
}
"""What a facility manager calls each kind of unit; a station is named by its building alone."""
_METER_NAMES = {MeterKind.CHILLED_WATER: "chilled-water meter", MeterKind.ELECTRICITY: "electricity meter"}


def place_name(
    kind: str | None,
    entity: str | None,
    *,
    name: str | None = None,
    rooms: Sequence[str] = (),
    building: str | None = None,
    meter_kind: str | None = None,
) -> str:
    """What a facility manager calls a finding's place, built from the graph, with no ids.

    A zone is named by the rooms it serves: one room by its name ("Computer laboratory"), numbered
    rooms of one kind by the kind and the number range ("Classrooms 110-112", with an en dash). A
    unit is named by its kind and number within its building ("Library air unit 1"), or by its own
    name when its id has no number ("Ballroom air unit"); a station or a meter by its building. Anything
    else falls back to its own name, then its building's.
    """
    where = building or "Site"
    if kind == Label.ZONE:
        return _rooms_name(rooms) or f"{where} zone"
    if kind in (Label.ROOM, Label.GUEST_ROOM) and name:
        return name
    if kind == Label.COOLING_PLANT:
        return name or "District cooling plant"
    if kind == Label.METER:
        known = meter_kind in set(MeterKind)
        return f"{where} {_METER_NAMES[MeterKind(meter_kind)] if known else 'meter'}"
    unit = _UNIT_NAMES.get(kind or "")
    number = _NUMBERED.match(entity or "") if kind != Label.ETS else None
    if unit is None or (number is None and name and kind != Label.ETS):
        return name or where
    unit += f" {int(number['number'])}" if number else ""
    return f"{building} {unit}" if building else unit[0].upper() + unit[1:]


def _rooms_name(rooms: Sequence[str]) -> str | None:
    """Rooms by kind and number: "Classrooms 102-107", "Offices 3, 5 and 7"; one room by its name."""
    if not rooms:
        return None
    if len(rooms) == 1:
        return rooms[0]
    parts = [m for m in (_NUMBERED.match(r) for r in rooms) if m]
    if len(parts) < len(rooms):
        return f"{rooms[0]} and {len(rooms) - 1} more rooms"
    kinds = {m["kind"] for m in parts}
    kind = _plural(kinds.pop()) if len(kinds) == 1 else "Rooms"
    numbers = sorted((m["number"] for m in parts), key=int)
    values = [int(n) for n in numbers]
    if values == list(range(values[0], values[0] + len(values))):
        return f"{kind} {numbers[0]}{_EN_DASH}{numbers[-1]}"
    if len(numbers) <= 3:
        return f"{kind} {', '.join(numbers[:-1])} and {numbers[-1]}"
    return f"{len(numbers)} {kind.lower()}"


def _plural(kind: str) -> str:
    """A room kind with its last word in the plural, by the regular English rules room names need."""
    head, _, last = kind.rpartition(" ")
    if last.endswith("y") and last[-2:-1] not in "aeiou":
        last = last[:-1] + "ies"
    elif last.endswith(("s", "x", "ch", "sh")):
        last += "es"
    else:
        last += "s"
    return f"{head} {last}" if head else last


def _place_of(row: dict[str, Any], building: str | None) -> str:
    """The place of a candidate row: the entity the finding is on; for a point, what it reports on."""
    on: dict[str, Any] = {"kind": row["on_kind"], "id": row["on_id"], "name": row["on_name"]}
    if on["kind"] == Label.POINT and row["point_of"]:
        on = dict(row["point_of"][0])
    if on["kind"] is None and row["meter"] is not None:
        # a meter is named by what it meters: its building, or the unit it sits on
        metered = dict(row["metered"][0]) if row["metered"] else {"kind": Label.METER, "id": row["meter"]}
        if metered["kind"] == Label.BUILDING and building:
            return building
        on = {"kind": metered["kind"], "id": metered["id"], "name": metered.get("name")}
    return place_name(
        None if on["kind"] is None else str(on["kind"]),
        None if on["id"] is None else str(on["id"]),
        name=None if on["name"] is None else str(on["name"]),
        rooms=[str(r["name"]) for r in row["rooms"] if r.get("name")],
        building=building,
        meter_kind=None if row["meter_kind"] is None else str(row["meter_kind"]),
    )


# --- Values: a number with its method, or none and why -----------------------------------------


def _fault_value(db: relate.Connection, catalog: Catalog, row: dict[str, Any]) -> _Value:
    """What fixing the fault saves, as electricity.

    A zone cooled while its rooms had no class is sized from the cooling its unit delivered in the
    finding's own unscheduled hours, which the fault detector recorded; a unit with its own
    chilled-water meter, from the screening estimate the fault detector made on that meter
    (:mod:`barid.fdd.estimate`). Any other finding takes the saving estimator's number when it has
    one; otherwise the value is none, with the reason. An open finding's value is a year's worth.
    """
    finding, rule = str(row["id"]), row["rule"]
    still_open = row["status"] == "open"
    if (metered := _metered_value(db, row, still_open=still_open)) is not None:
        return metered
    try:
        est = estimate(db, catalog, [finding])
    except EstimateError as exc:
        return _none(_sentence(f"Barid cannot size it: {exc}"))
    if est.kwh is None:
        return _none(_sentence(est.reason or f"Barid has no estimator for {rule}"))
    if est.kwh > 0:
        value = _estimated(est)
        if still_open and not value.per_year:
            value = _per_year(db, value, est.inputs.get("meter"), row)
        return value
    if est.measure == "zone_standby":
        return _unscheduled_value(db, row, still_open=still_open)
    return _none(
        "The affected days used no more cooling than comparable days, so there is no saving to state."
    )


def _estimated(est: SavingEstimate) -> _Value:
    """The saving estimator's number, restated as electricity, with its method in the note."""
    kind = MeterKind.CHILLED_WATER if est.unit == "kWh_th" else MeterKind.ELECTRICITY
    query, day_types = _VALUE_QUERY.get(est.measure or "", (None, None))
    central = impact(est.kwh or 0.0, kind)
    return _Value(
        what="saving",
        basis="estimate",
        kwh=round(central.saved_kwh_elec, 1),
        low=_elec(est.kwh_low, kind),
        high=_elec(est.kwh_high, kind),
        qar=round(central.saved_qar, 0),
        tco2=round(central.saved_tco2, 2),
        period=est.period,
        source=est.estimate_id,
        note=_sentence(f"Estimated by {est.method}; the range is its low and high case"),
        query=query,
        day_types=day_types,
        per_year=est.measure == "zone_standby",
    )


def _unscheduled_value(db: relate.Connection, row: dict[str, Any], *, still_open: bool) -> _Value:
    """A zone's saving from the cooling it received while none of its rooms had a class.

    The fault detector summed that cooling over the finding's own hours (the zone's floor-area
    share of its unit's chilled-water meter); a standby setting avoids the estimator's share of
    it. An open finding's total is carried to a year.
    """
    delivered, hours = row["cooling_kwh"], int(row["cooling_hours"] or 0)
    if delivered is None:
        return _none(
            "Barid cannot size it: no unit with its own chilled-water meter serves this zone, "
            "so the cooling of its empty hours is not known."
        )
    low, high = STANDBY_RANGE
    central = impact(float(delivered) * STANDBY_FRACTION, MeterKind.CHILLED_WATER)
    if central.saved_kwh_elec < MIN_KWH:
        return _none(
            f"Its unit metered almost no cooling in this finding's {_hours(hours, 'unscheduled')}: "
            "the rooms were cool because the weather was, not because they were cooled."
        )
    meter = str(row["cooling_meter"])
    first, last = _day(row["first_seen"]), _day(row["last_seen"])
    value = _Value(
        what="saving",
        basis="estimate",
        kwh=round(central.saved_kwh_elec, 1),
        low=_elec(float(delivered) * low, MeterKind.CHILLED_WATER),
        high=_elec(float(delivered) * high, MeterKind.CHILLED_WATER),
        qar=round(central.saved_qar, 0),
        tco2=round(central.saved_tco2, 2),
        period=f"the finding's {_hours(hours, 'unscheduled')}, {first:%d %b %Y} to {last:%d %b %Y}",
        source=str(row["id"]),
        note=(
            f"Estimated from the cooling {meter} delivered in this finding's unscheduled hours, "
            f"{float(row['cooling_share'] or 0.0):.0%} of it by floor area, times the "
            f"{STANDBY_FRACTION:.0%} ({low:.0%}-{high:.0%}) a standby setting avoids."
        ),
    )
    return _per_year(db, value, meter.split(", ", maxsplit=1)[0], row) if still_open else value


def _metered_value(db: relate.Connection, row: dict[str, Any], *, still_open: bool) -> _Value | None:
    """The value the fault detector read from the finding's own meter, if it recorded one."""
    if row["cooling_kwh"] is not None:
        return _unscheduled_value(db, row, still_open=still_open)
    if row["screening_kwh"] is not None:
        return _screening_value(db, row, still_open=still_open)
    return None


def _screening_value(db: relate.Connection, row: dict[str, Any], *, still_open: bool) -> _Value:
    """The fault detector's screening estimate on the unit's own chilled-water meter, as electricity.

    It is the meter's use in the finding's flagged hours less the same local hours of the 28 days
    before; a total that nets to nothing is no saving, and the card says so instead of a zero.
    """
    meter, kwh = str(row["screening_meter"]), float(row["screening_kwh"])
    central = impact(kwh, MeterKind.CHILLED_WATER)
    if central.saved_kwh_elec < MIN_KWH:
        return _none(
            f"{meter} used no more cooling in the flagged hours than in the same hours of the 28 days "
            "before, so the screening estimate has no saving to state; that baseline does not follow "
            "the weather."
        )
    first, last = _day(row["first_seen"]), _day(row["last_seen"])
    days = (
        f" on {first.day} {first:%b %Y}"
        if first == last
        else f", {first.day} {first:%b %Y} to {last.day} {last:%b %Y}"
    )
    value = _Value(
        what="saving",
        basis="estimate",
        kwh=round(central.saved_kwh_elec, 1),
        low=_elec(row["screening_low"], MeterKind.CHILLED_WATER),
        high=_elec(row["screening_high"], MeterKind.CHILLED_WATER),
        qar=round(central.saved_qar, 0),
        tco2=round(central.saved_tco2, 2),
        period=f"the finding's flagged hours{days}",
        source=str(row["id"]),
        note=_sentence(str(row["screening_method"] or f"A screening estimate on {meter}")),
    )
    return _per_year(db, value, meter, row) if still_open else value


def _beside(kwh: float | None) -> tuple[float | None, float | None]:
    """The money and the carbon beside a card's electricity, from the kWh the card shows.

    A sum over zones or a year's scaling works on the kWh and derives these two afterwards:
    adding or scaling amounts that were already rounded drifts from the kWh beside them.
    """
    if kwh is None:
        return None, None
    worth = impact(kwh, MeterKind.ELECTRICITY)
    return round(worth.saved_qar, 0), round(worth.saved_tco2, 2)


def _per_year(db: relate.Connection, value: _Value, meter: object, row: dict[str, Any]) -> _Value:
    """An open finding's estimate carried to a year, as if it continues.

    The finding's total is scaled by its meter's use over the 365 days to the finding's last day
    against the meter's use over the finding's own days, so a fault seen only in summer is not
    counted as if every month were summer. Without the meter's days the calendar scales it.

    Carrying a few weeks to a year is the largest assumption in the figure, so when both carries
    exist the range spans them: its low case is the low estimate carried the smaller way, its high
    case the high estimate carried the larger way. The figure itself keeps the seasonal carry.
    """
    first, last = _day(row["first_seen"]), _day(row["last_seen"])
    calendar = 365.0 / ((last - first).days + 1)
    factor = calendar
    basis = "the calendar"
    if meter:
        found = db.execute(
            _METER_YEAR,
            {
                "meter": str(meter),
                "since": (last - dt.timedelta(days=364)).isoformat(),
                "until": last.isoformat(),
                "first": first.isoformat(),
            },
        ).fetchall()
        year = dict(found[0]) if found else {}
        if year.get("span") and year.get("days"):
            factor = float(year["year"]) / float(year["span"]) * 365.0 / float(year["days"])
            basis = f"the seasonal use of {meter}"
        elif year.get("days"):
            # The meter's daily record stops before the finding (a live night): a few hours carried
            # to a year by the calendar alone would multiply them by every day, closed or not.
            return replace(
                value,
                note=(
                    f"{value.note} Not carried to a year: {meter} has no daily total for the "
                    f"finding's days yet, so its season cannot scale them; the figure is its own hours."
                ),
            )
    smaller, larger = min(factor, calendar), max(factor, calendar)

    def scale(number: float | None, by: float) -> float | None:
        return None if number is None else round(number * by, 1)

    kwh = scale(value.kwh, factor)
    qar, tco2 = _beside(kwh)
    note = f"{value.note} Carried to a year by {basis}."
    if factor != calendar and value.kwh is not None:
        other = scale(value.kwh, calendar) or 0.0
        note += (
            f" Carried by the calendar instead it would be {other:,.0f} kWh; the range spans both carries."
        )
    return replace(
        value,
        kwh=kwh,
        low=scale(value.low, smaller),
        high=scale(value.high, larger),
        qar=None if value.qar is None else qar,
        tco2=None if value.tco2 is None else tco2,
        period=f"per year if it continues, at its rate since {first:%d %b %Y}",
        note=note,
        per_year=True,
    )


MIN_RANGE_SHARE = 0.01
"""A range narrower than 1 % of its figure, or than 1 kWh, is not shown (:func:`shown_range`)."""


def shown_range(value: _Value) -> _Value:
    """The value as a card shows it: no range that would claim more precision than the estimate has.

    A low and a high case that differ by less than :data:`MIN_RANGE_SHARE` of the figure (a closed
    day's flat baseline, or a unit that was off at the same hours on every baseline day) say only
    that the baseline cases agree, not that the figure is known that closely, so the card drops the
    range and says why.
    """
    if value.kwh is None or value.low is None or value.high is None:
        return value
    if value.high - value.low >= max(MIN_RANGE_SHARE * abs(value.kwh), 1.0):
        return value
    why = (
        "No range is shown: its low and high cases differ by less than 1 % of it, which would make the "
        "figure look more certain than an estimate is."
    )
    return replace(value, low=None, high=None, note=f"{value.note} {why}" if value.note else why)


def _sentence(text: str) -> str:
    """One plain sentence: a capital first letter and a closing full stop."""
    text = " ".join(text.split()).rstrip(".")
    return text[:1].upper() + text[1:] + "."


def _day(text: object) -> dt.date:
    return _instant(str(text)).date()


def _anomaly_value(row: dict[str, Any], meter: str | None) -> _Value:
    """An anomaly's residual on its meter, restated as electricity: energy above the expected band."""
    kind = MeterKind(str(row["meter_kind"])) if row["meter_kind"] else MeterKind.ELECTRICITY
    residual = float(row["residual_kwh"])
    if residual <= 0:
        less = f"It used {abs(residual):,.0f} {_unit(kind)} less than the model expected"
        return replace(_none(f"{less}, so there is no excess to value."), what="excess")
    excess = impact(residual, kind)
    return _Value(
        what="excess",
        basis="estimate",
        kwh=round(excess.saved_kwh_elec, 1),
        qar=round(excess.saved_qar, 0),
        tco2=round(excess.saved_tco2, 2),
        period=f"the day {row['day']}",
        source=str(row["id"]),
        note=f"Measured use on {meter} minus the use the baseline model expected.",
        query="agent_daily_energy",
    )


def _elec(kwh: float | None, kind: MeterKind) -> float | None:
    return None if kwh is None else round(impact(kwh, kind).saved_kwh_elec, 1)


def _unit(kind: object) -> str:
    return "kWh of cooling" if kind == MeterKind.CHILLED_WATER else "kWh"


def _detected(row: dict[str, Any]) -> str:
    """When the finding was detected; a finding without a time cannot be dated or ranked, so it fails."""
    if row["detected"] is None:
        msg = f"finding {row['id']} has no detection time (detected_at, first_seen or from)"
        raise ValueError(msg)
    return str(row["detected"])


def _instant(text: str) -> dt.datetime:
    """A Relate zoned date-time as text (``...+03:00[Asia/Qatar]``) as an aware datetime."""
    return dt.datetime.fromisoformat(text.split("[", 1)[0])
