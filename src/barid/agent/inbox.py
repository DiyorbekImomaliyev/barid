"""The inbox: one card per finding, built from the graph by code and read back by one query.

The ambient agent posts a card for every finding that is open or that a recorded judgment is
about; a card already in the inbox is refreshed. Everything on a card is computed here, once,
so the CLI and the browser show the same words and numbers:

* the text: a judgment's claim when one explains the finding (``text_source = model``),
  otherwise the code fallback: the rule engine's note for a fault, a sentence for an anomaly;
* the value, headline first: **electricity in kWh**, converted from the meter's thermal kWh by
  :func:`barid.mv.impact.impact`, with money and CO2 beside it. A card built here is an
  ``estimate`` (a screening number from :mod:`barid.agent.savings`, or an anomaly's residual)
  or ``none`` with the reason. ``measured`` exists only at read time, from an M&V outcome
  with verdict ``verified`` on the approved work order (``queries/catalog/agent_inbox``);
* the work order approval would open, and the two plain lines on what approval does;
* the rank: severity, then value, then the newest finding.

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
from dataclasses import dataclass
from typing import Any, Literal, TypedDict
from zoneinfo import ZoneInfo

import relate

from barid.agent.memory import refresh
from barid.agent.savings import SCHEDULE_DAY_TYPES, EstimateError, estimate
from barid.catalog import Catalog
from barid.mv.impact import MeterKind, impact
from barid.schema import Label, Rel
from barid.store import run, transaction

__all__ = [
    "CARD_STATES",
    "EFFECT_LINE_2",
    "SEVERITY_ORDER",
    "CardDecision",
    "CardDraft",
    "CardEvidence",
    "CardFinding",
    "CardFlags",
    "CardNote",
    "CardValue",
    "CardWhere",
    "InboxCard",
    "build_cards",
    "draft_cards",
    "effect_text",
    "read_cards",
]

CARD_STATES = ("new", "suppressed", "approved", "dismissed", "withdrawn", "verified")
SEVERITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1}
"""Higher first; a finding without a rule-derived level ranks after every level."""

EFFECT_LINE_2 = "This does not change the building by itself. Barid never touches equipment."

_VALUE_QUERY: dict[str, tuple[str, list[str] | None]] = {
    "zone_standby": ("agent_saving_zone_inputs", None),
    **{measure: ("agent_saving_days", day_types) for measure, day_types in SCHEDULE_DAY_TYPES.items()},
}
"""The catalogue read behind each measure's estimate, with the day types the estimator compares."""

_CANDIDATES = f"""
MATCH (f:{Label.FINDING})
WHERE f.status = 'open'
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
       r.causes AS causes,
       u.id AS on_id,
       u:{Label.ZONE} AS on_zone,
       m.id AS meter,
       m.kind AS meter_kind,
       COLLECT {{
         MATCH (f)-[:{Rel.SYMPTOM_IN}]->(z:{Label.ZONE}) RETURN z.id ORDER BY z.id LIMIT 50 }} AS zones,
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
         MATCH (f)-[:{Rel.ON_METER}]->()-[:{Rel.METERS}]->(b:{Label.BUILDING}) RETURN b.id LIMIT 5 }}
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
"""Findings that get a card, with what code needs to render it. A finding is on one entity."""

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
    severity: str | None
    safety_floor: bool
    first_seen: str | None
    last_seen: str | None


class CardWhere(TypedDict):
    site: str | None
    building: str | None
    zone: str | None
    unit: str | None
    meter: str | None
    zones: list[str]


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
    effect_text: str
    opened_at: str
    updated_at: str | None
    finding: CardFinding
    where: CardWhere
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
    opened_at: str
    last_seen: str
    judgment: str | None
    title: str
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

    @property
    def card_id(self) -> str:
        return f"C-{self.finding}"

    def rank_key(self) -> tuple[int, bool, float, float, str]:
        """Severity, then value (unsized last), then the newest finding, then the id."""
        kwh = self.value.kwh
        return (
            -SEVERITY_ORDER.get(self.severity or "", 0),
            kwh is None,
            -(kwh or 0.0),
            -_instant(self.last_seen).timestamp(),
            self.finding,
        )

    def params(self, rank: int) -> dict[str, Any]:
        """The parameters of ``card_upsert``."""
        v = self.value
        return {
            "finding": self.finding,
            "opened_at": self.opened_at,
            "rank": rank,
            "judgment": self.judgment,
            "title": self.title,
            "summary": self.summary,
            "recommended_action": self.recommended_action,
            "work_order": self.work_order,
            "effect_text": self.effect_text,
            "severity": self.severity,
            "site": self.site,
            "building": self.building,
            "zone": self.zone,
            "unit": self.unit,
            "meter": self.meter,
            "zones": self.zones,
            "simulated": self.simulated,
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


def effect_text(work_order: str, action: str, *, sized: bool, opens: bool = True) -> str:
    """The two plain lines on what approval does and does not do, the same on every surface.

    They are rendered from the approve command and its work order: the work order it authorises
    (the card's, unless the command names another), whether approval opens it (a new or a
    proposed one) or adds the card to one already open, and the action it carries out. The
    card stores the lines for the default command; a preview renders them for the command given.
    """
    measuring = "the saving" if sized else "the result on the meter"
    doing = _clause(action)
    first = (
        f"If you approve: work order {work_order} is opened to {doing}, "
        f"and Barid starts measuring {measuring}."
        if opens
        else f"If you approve: this card joins open work order {work_order}, to {doing}, "
        f"and Barid measures {measuring} with it."
    )
    return f"{first}\n{EFFECT_LINE_2}"


def _clause(action: str) -> str:
    """An action sentence as a clause after "to": no closing stop; lower-case first word unless a name."""
    text = " ".join(action.split()).rstrip(".")
    if len(text) > 1 and text[0].isupper() and text[1].islower():
        return text[0].lower() + text[1:]
    return text


def draft_cards(db: relate.Connection, catalog: Catalog) -> list[CardDraft]:
    """Render the card of every finding that gets one, in rank order."""
    rows = db.execute(_CANDIDATES, {"limit": MAX_CARDS + 1}).fetchall()
    if len(rows) > MAX_CARDS:
        msg = f"more than {MAX_CARDS} findings to card; check the detectors before building the inbox"
        raise RuntimeError(msg)
    places = _places(db)
    drafts = [_draft(db, catalog, dict(row), places) for row in rows]
    return sorted(drafts, key=CardDraft.rank_key)


def build_cards(db: relate.Connection, catalog: Catalog, *, at: dt.datetime | None = None) -> list[str]:
    """Post or refresh every card, then record memory's verdict on them as of ``at`` (default now).

    Both happen in one transaction; returns the card ids in rank order.
    """
    drafts = draft_cards(db, catalog)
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

    if row["anomaly"]:
        value = _anomaly_value(row, meter)
        day = str(row["day"])
        what = "cooling" if row["meter_kind"] == MeterKind.CHILLED_WATER else "electricity"
        title = f"{where_name or meter} used more {what} than expected on {day}"
        fallback = (
            f"Meter {meter} recorded {float(row['residual_kwh']):,.0f} {_unit(row['meter_kind'])} more than "
            f"the expected use on {day}, and nothing in the graph explains it yet."
        )
        fallback_action = (
            f"Check what ran in {where_name or 'the building'} on {day}; if the use was expected, say so."
        )
        tz = place.tz if place else "UTC"
        opened = dt.datetime.combine(row["day"], dt.time(), ZoneInfo(tz)).isoformat()
    elif row["gap"]:
        value = _Value(
            what="saving", basis="none", note="A data gap has no energy value: a rule could not judge."
        )
        title = f"Data missing: {row['rule_title'] or on_id or finding}"
        fallback = str(row["gap_reason"])
        fallback_action = f"Restore the data feed of {on_id or meter or 'the silent point'}."
        opened = _detected(row)
    else:
        value = _fault_value(db, catalog, finding, str(row["rule"]) if row["rule"] else None)
        target = on_id or finding
        title = f"{row['rule_title']}: {target}" if row["rule_title"] else f"Fault on {target}"
        fallback = str(row["note"]) if row["note"] else title
        causes = [str(c) for c in (row["causes"] or [])][:3]
        fallback_action = (
            f"Check {target}; the likely causes are {'; '.join(causes)}." if causes else f"Check {target}."
        )
        opened = _detected(row)

    proposal = judgment["work_order"] if judgment else None
    work_order = str(proposal) if proposal else "WO-" + hashlib.sha256(finding.encode()).hexdigest()[:12]
    action = judgment["action"] if judgment and judgment["action"] else fallback_action
    return CardDraft(
        finding=finding,
        opened_at=opened,
        last_seen=str(row["last_seen"]) if row["last_seen"] else opened,
        judgment=str(judgment["id"]) if judgment else None,
        title=title,
        summary=str(judgment["claim"]) if judgment else fallback,
        recommended_action=str(action),
        work_order=work_order,
        effect_text=effect_text(
            work_order,
            str(action),
            sized=bool(value.kwh),
            opens=judgment is None or judgment["status"] in (None, "proposed"),
        ),
        severity=None if row["severity"] is None else str(row["severity"]),
        site=place.site if place else None,
        building=buildings[0] if buildings else None,
        zone=zone,
        unit=unit,
        meter=meter,
        zones=[str(z) for z in row["zones"]],
        simulated=simulated,
        value=value,
    )


def _fault_value(db: relate.Connection, catalog: Catalog, finding: str, rule: str | None) -> _Value:
    """The estimator's saving for fixing this one fault, restated as electricity."""
    try:
        est = estimate(db, catalog, [finding])
    except EstimateError as exc:
        return _Value(what="saving", basis="none", note=str(exc))
    if est.kwh is None:
        return _Value(what="saving", basis="none", note=est.reason or f"No estimator for {rule}.")
    kind = MeterKind.CHILLED_WATER if est.unit == "kWh_th" else MeterKind.ELECTRICITY
    query, day_types = _VALUE_QUERY.get(est.measure or "", (None, None))
    central = impact(est.kwh, kind)
    note = None
    if est.kwh == 0:
        note = "The estimate is zero: " + (
            "none of the zone's teaching area is unscheduled."
            if est.measure == "zone_standby"
            else "the affected days used no more cooling than comparable days."
        )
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
        note=note,
        query=query,
        day_types=day_types,
    )


def _anomaly_value(row: dict[str, Any], meter: str | None) -> _Value:
    """An anomaly's residual on its meter, restated as electricity: energy above the expected band."""
    kind = MeterKind(str(row["meter_kind"])) if row["meter_kind"] else MeterKind.ELECTRICITY
    excess = impact(float(row["residual_kwh"]), kind)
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
