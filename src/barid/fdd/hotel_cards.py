"""The hotel's inbox judged against the planted faults: how many cards each fault became.

The cards are the ones the hotel store ships, written by the build's last hook from the findings
the rules wrote: one card per rule, episode and shared cause (:mod:`barid.fdd.groups`). This reads
each card with all its findings (its RAISED_FOR and COVERS edges) and scores the cards against the
twin's ground truth (H1-H8). The criteria come first and nothing is tuned to the truth:

* a planted fault should become **one card** (one open card while it still runs);
* a finding is **inside** a fault when its rule is the fault's rule, it is on an entity the fault
  affects, and its dates overlap the fault's;
* an open card **matches** the fault holding most of its findings, and its **cause is the
  planted one** when what its rooms share holds exactly the fault's rooms (a floor fault on its
  floors, the PMS link on the whole building) or, for a unit's card, the unit is the fault's.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

import relate

from barid.fdd.estimate import CHECKED_ROOM_RULES, UNCHECKED_ROOM_REASON
from barid.fdd.hotel import TARGET_RULE, Truth

__all__ = ["NOT_METERED", "after_checkout", "score_cards"]

_CARDS = """
MATCH (c:InboxItem)-[:RAISED_FOR]->(lead:Finding)-[:DETECTED_BY]->(r:Rule)
RETURN c.id AS card, c.rank AS rank, c.title AS title, coalesce(c.shared, []) AS shared,
       c.rooms AS rooms, c.rooms_open AS rooms_open, lead.status AS status, r.id AS rule,
       coalesce(r.safety_floor, false) AS safety_floor, c.value_basis AS basis, c.value_kwh AS kwh,
       c.value_low AS low, c.value_high AS high, c.value_period AS period, c.value_note AS note,
       lead.estimate_meter AS meter,
       COLLECT {
         MATCH (c)-[:RAISED_FOR|COVERS]->(f:Finding)-[:ON]->(x)
         RETURN {id: f.id, on: x.id, first: toString(f.first_seen), last: toString(f.last_seen),
                 kwh_th: f.fan_coil_cooling_kwh, avoidable: f.fan_coil_avoidable_kwh,
                 avoidable_low: f.fan_coil_avoidable_low_kwh, avoidable_high: f.fan_coil_avoidable_high_kwh,
                 spells: f.fan_coil_spells, compared: f.fan_coil_spells_compared} AS f
         LIMIT 10000
       } AS findings
ORDER BY rank
"""
_HOLDS = """
MATCH (u) WHERE u.id IN $ids
MATCH (u) (()-[:HAS_FLOOR|HAS_ZONE|SERVES|HAS_PART]->()){1,2} (z:Zone)-[:HAS_ROOM]->(:GuestRoom)
RETURN DISTINCT z.id AS zone
"""

_AFTER_CHECKOUT = """
UNWIND $ids AS id
MATCH (f:Finding {id: id})-[:ON]->(:Zone)-[:HAS_ROOM]->(room:GuestRoom)
WITH DISTINCT f, room, date(f.first_seen - duration({hours: 12})) AS night
WITH f, night,
     EXISTS { MATCH (room)<-[:IN_ROOM]-(s:RoomStay)
              WHERE s.status = 'rented' AND s.arrive <= night AND night < s.depart } AS sold,
     EXISTS { MATCH (room)<-[:IN_ROOM]-(s:RoomStay) WHERE s.status = 'rented' AND s.depart = night } AS left
RETURN count(f) AS findings, count(CASE WHEN NOT sold THEN 1 END) AS unsold,
       count(CASE WHEN NOT sold AND left THEN 1 END) AS after_checkout
"""


@dataclass(frozen=True, slots=True)
class AfterCheckout:
    """Of some guest-room findings, how many began in an unsold room, and how many of those the
    night after a guest checked out. A finding's night is the one before the morning it began (a
    room's humidity peaks at dawn): sold when a rented stay covers it, after a check-out when a
    rented stay ended that day."""

    findings: int
    unsold: int
    after_checkout: int

    @property
    def most(self) -> bool:
        """Most of the findings began the night after a check-out, in an unsold room."""
        return 2 * self.after_checkout > self.findings


def after_checkout(db: relate.Connection, finding_ids: Sequence[str]) -> AfterCheckout:
    """How many of these guest-room findings began in an unsold room, and the night after a check-out."""
    rows = db.execute(_AFTER_CHECKOUT, {"ids": list(finding_ids)}).fetchall()
    row = rows[0] if rows else {"findings": 0, "unsold": 0, "after_checkout": 0}
    return AfterCheckout(int(row["findings"]), int(row["unsold"]), int(row["after_checkout"]))


NOT_METERED = (
    "No meter sees a guest room: the riser meters (HTL-RISER-E-M-CHW, HTL-RISER-W-M-CHW) each carry "
    "a stack of 150 rooms and the corridor fresh-air unit's meter carries every corridor and room, so "
    "a room card's kWh is an engineering estimate from its fan coils (below), not a meter's reading. "
    "Low delta-T at the ETS wastes plant efficiency, not metered chilled water. No meter measures "
    "electricity per unit either: a card's kWh is chilled water converted to plant electricity at the "
    "plant's kW/TR."
)
"""What the hotel's cards cannot size, and why, in the report's words."""


@dataclass(frozen=True, slots=True)
class _Found:
    id: str
    on: str
    first: dt.date
    last: dt.date
    kwh_th: float | None = None
    """The fan coil's cooling in the finding's flagged time, when the rule's repair stops cooling."""
    avoidable: tuple[float, float, float] | None = None
    """What it used beyond rooms whose control worked over the same hours: median, low and high."""
    spells: tuple[int, int] = (0, 0)
    """Its spells, and how many of them had peers to compare."""


def _date(text: object, tz: ZoneInfo) -> dt.date:
    return dt.datetime.fromisoformat(str(text).split("[", 1)[0]).astimezone(tz).date()


def _inside(found: _Found, rule: str, truth: Truth) -> bool:
    return (
        rule == TARGET_RULE.get(truth.kind)
        and found.on in truth.entities
        and found.first <= truth.end
        and found.last >= truth.start
    )


def _holds(db: relate.Connection, ids: Sequence[str]) -> frozenset[str]:
    return frozenset(str(r["zone"]) for r in db.execute(_HOLDS, {"ids": list(ids)}).fetchall())


def _kwh(row: Mapping[str, Any], key: str = "kwh") -> float | None:
    return None if row[key] is None else round(float(row[key]), 1)


def score_cards(db: relate.Connection, truths: Sequence[Truth], *, tz: str) -> dict[str, Any]:
    """The ``cards`` section of ``reports/fdd/hotel_scenarios.json``."""
    zone = ZoneInfo(tz)
    rows = [dict(r) for r in db.execute(_CARDS).fetchall()]
    found = {
        r["card"]: [
            _Found(
                str(f["id"]),
                str(f["on"]),
                _date(f["first"], zone),
                _date(f["last"], zone),
                None if f["kwh_th"] is None else float(f["kwh_th"]),
                None
                if f["avoidable"] is None
                else (float(f["avoidable"]), float(f["avoidable_low"]), float(f["avoidable_high"])),
                (int(f["spells"] or 0), int(f["compared"] or 0)),
            )
            for f in r["findings"]
        ]
        for r in rows
    }
    faults = []
    for truth in truths:
        counts = Counter(
            r["card"] for r in rows for f in found[r["card"]] if _inside(f, str(r["rule"]), truth)
        )
        cards = [r for r in rows if r["card"] in counts]
        faults.append(
            {
                "id": truth.id,
                "rule": TARGET_RULE.get(truth.kind),
                "cards": len(cards),
                "open_cards": sum(1 for r in cards if r["status"] == "open"),
                "findings": sum(counts.values()),
                "on_its_main_card": round(max(counts.values()) / sum(counts.values()), 3) if counts else None,
                "titles": [str(r["title"]) for r in cards],
            }
        )
    opened = []
    for r in (r for r in rows if r["status"] == "open"):
        mine = found[r["card"]]
        best = max(truths, key=lambda t: sum(_inside(f, str(r["rule"]), t) for f in mine))
        inside = sum(_inside(f, str(r["rule"]), best) for f in mine)
        if r["shared"]:
            planted = inside > 0 and _holds(db, r["shared"]) == best.entities
        else:
            planted = inside == len(mine) and r["rooms"] is None
        opened.append(
            {
                "rank": r["rank"],
                "title": r["title"],
                "rule": r["rule"],
                "safety_floor": r["safety_floor"],
                "kwh": _kwh(r),
                "basis": r["basis"],
                "matches": best.id if inside else None,
                "inside": round(inside / len(mine), 3) if mine else None,
                "cause_is_the_planted_one": planted,
            }
        )
    return {
        "open": len(opened),
        "ended": len(rows) - len(opened),
        "faults": faults,
        "open_cards": opened,
        "estimates": [
            {
                "title": r["title"],
                "kwh": _kwh(r),
                "low": _kwh(r, "low"),
                "high": _kwh(r, "high"),
                "period": r["period"],
                "meter": r["meter"],
            }
            for r in rows
            if r["basis"] == "estimate"
        ],
        "not_metered": NOT_METERED,
        "room_estimates": _room_estimates(rows, found, truths),
        "humid": [
            {
                "title": r["title"],
                "status": r["status"],
                "shared": bool(r["shared"]),
                **_counts(db, found[r["card"]]),
            }
            for r in rows
            if r["rule"] == "guest_room_humidity_high"
        ],
    }


def _counts(db: relate.Connection, found: Sequence[_Found]) -> dict[str, int]:
    counts = after_checkout(db, [f.id for f in found])
    return {"findings": counts.findings, "unsold": counts.unsold, "after_checkout": counts.after_checkout}


def _room_estimates(
    rows: Sequence[Mapping[str, Any]], found: Mapping[str, Sequence[_Found]], truths: Sequence[Truth]
) -> list[dict[str, Any]]:
    """Each guest-room fault's engineering estimate (kWh_th) beside the cooling the twin says it cost.

    The estimate sums, over the fault's findings, what each used beyond rooms whose control worked
    over the same hours (:func:`barid.fdd.estimate.with_fan_coil_cooling`), with the middle half of
    those comparisons as its range; the truth is the twin's counterfactual run with the fault
    switched off. Both are chilled water; the cards convert it to plant electricity at the same
    0.9 kW per TR the truth's plant column uses. Whether a rule's cards carry the number is
    :data:`barid.fdd.estimate.CHECKED_ROOM_RULES`, which a test holds to this table.
    """
    out: list[dict[str, Any]] = []
    for truth in truths:
        rule = TARGET_RULE.get(truth.kind)
        if rule is None or not rule.startswith("guest_room_"):
            continue
        inside = [f for r in rows for f in found[r["card"]] if _inside(f, str(r["rule"]), truth)]
        delivered = [f.kwh_th for f in inside if f.kwh_th is not None]
        sized = [f.avoidable for f in inside if f.avoidable is not None]
        estimate = low = high = None
        if sized:
            estimate, low, high = (round(sum(s[k] for s in sized), 1) for k in range(3))
        real = truth.impact_kwh_th
        held = None if low is None or high is None or real is None else low <= real <= high
        out.append(
            {
                "id": truth.id,
                "rule": rule,
                "findings": len(inside),
                "sized": len(sized),
                "spells": sum(f.spells[0] for f in inside),
                "compared": sum(f.spells[1] for f in inside),
                "fan_coil_kwh_th": round(sum(delivered), 1) if delivered else None,
                "estimate_kwh_th": estimate,
                "low_kwh_th": low,
                "high_kwh_th": high,
                "truth_kwh_th": real,
                "ratio": round(estimate / real, 2) if estimate is not None and real else None,
                "inside_range": held,
                "carries_a_number": rule in CHECKED_ROOM_RULES,
                "why_not": (
                    None
                    if rule in CHECKED_ROOM_RULES
                    else UNCHECKED_ROOM_REASON.get(rule, "drying a room costs cooling")
                ),
            }
        )
    return out
