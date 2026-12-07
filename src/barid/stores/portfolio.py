"""The portfolio store: what every site store adds up to, with nothing below building level.

Each site store is the whole truth about one site: its zones, rooms, equipment, points, stays,
findings and ledger. An owner with several sites asks questions none of them can answer alone:
which rule wastes the most across the sites, where the same cause repeats, whose fix measured
best, how much electricity each building used each month. The portfolio store holds the
aggregates those questions need and nothing a single-site owner would keep to themselves:

* each Site, DETAILED_IN the SiteStore it came from (its registry id and content fingerprint);
* its Buildings, cooling plants and energy transfer stations;
* the Rules each site RUNS, the Cause each rule's findings are diagnosed as, and per building a
  FLAGGED_BY edge to each rule with the count of its findings, the open ones, the cards those
  are grouped onto and the ones still to decide, and what the open cards price as electricity a
  year;
* the Interventions whose Outcome was measured, as MeasuredOutcomes (the result without its
  meter), with the causes they were applied against;
* electricity by building and Month (USED): the building's own meter plus the plant electricity
  its chilled water took;
* the calendar Events that affect a whole site, shared when two sites share them.

It reads the committed site bundles read-only and their meter streams under
``stores/timeseries/``, so it is built after them (``after`` in the registry). Every node keeps
its site-store id, so a portfolio answer leads straight back into the site store's detail.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pandas as pd
import relate

from barid.mv.impact import DEFAULT_FACTORS, MeterKind, impact
from barid.paths import BuildContext, bundle_path
from barid.schema import Label, Rel, stamp_labels
from barid.schema.portfolio import PortfolioLabel, PortfolioRel, apply_portfolio_schema
from barid.store import open_store

__all__ = [
    "PORTFOLIO_ID",
    "SITE_STORES",
    "build_portfolio_store",
    "contents",
    "fingerprint",
]

PORTFOLIO_ID = "qa-doh-portfolio"
SITE_STORES: tuple[str, ...] = ("qa-doh-campus", "qa-doh-hotel")
"""The site stores the portfolio adds up, by registry id."""

PER_YEAR = "per year"
"""How a card's ``value_period`` starts when its value is a year's rate (barid.agent.inbox)."""

_ELEC_PER_KWH_TH = impact(1.0, MeterKind.CHILLED_WATER).kwh_elec_per_kwh
"""Plant electricity per kWh of chilled water, the factor every card and outcome uses."""

Row = dict[str, Any]


# --- Reading a site store -----------------------------------------------------------------------

_BUNDLE = f"""
MATCH (b:{Label.BUNDLE})
RETURN b.id AS id, b.title AS title, b.licence AS licence, b.schema_version AS schema_version,
       b.relate_version AS relate_version, b.ledger_head AS ledger_head
"""
_SITE = f"MATCH (s:{Label.SITE}) RETURN s.id AS id, s.name AS name, s.tz AS tz, s.simulated AS simulated"
_BUILDINGS = f"""
MATCH (b:{Label.BUILDING})-[:{Rel.LOCATED_AT}]->(:{Label.SITE})
RETURN b.id AS id, b.name AS name, b.use_type AS use_type, b.floor_area_m2 AS floor_area_m2,
       b.keys AS keys, b.stars AS stars, b.year_built AS year_built
ORDER BY id
"""
_PLANT = f"""
MATCH (p:{Label.COOLING_PLANT})-[:{Rel.SUPPLIES_ETS}]->(e:{Label.ETS})
      -[:{Rel.SERVES_BUILDING}]->(b:{Label.BUILDING})
RETURN p.id AS plant, p.name AS plant_name, p.capacity_tr AS capacity_tr, e.id AS ets,
       e.contracted_tr AS contracted_tr, b.id AS building
ORDER BY ets
"""
_RULES = f"""
MATCH (r:{Label.RULE})
RETURN r.id AS id, r.title AS title, r.safety_floor AS safety_floor, r.phrase AS phrase
ORDER BY id
"""
_FINDINGS = f"""
MATCH (f:{Label.FINDING})-[:{Rel.DETECTED_BY}]->(r:{Label.RULE})
MATCH (f)-[:{Rel.ON}]->(x)
CALL (x) {{
  MATCH (b:{Label.BUILDING})-[:{Rel.HAS_FLOOR}]->(:{Label.FLOOR})-[:{Rel.HAS_ZONE}]->(x) RETURN b
  UNION
  MATCH (x)-[:{Rel.SERVES_BUILDING}]->(b:{Label.BUILDING}) RETURN b
  UNION
  MATCH (x) (()-[:{Rel.FEEDS}|{Rel.SERVES}]->()){{1,2}} (:{Label.ZONE})<-[:{Rel.HAS_ZONE}]-(:{Label.FLOOR})
        <-[:{Rel.HAS_FLOOR}]-(b:{Label.BUILDING})
  RETURN b
}}
RETURN f.id AS finding, f.status AS status, f.diagnosis AS cause, r.id AS rule, b.id AS building,
       date(f.first_seen) AS first_day, date(f.last_seen) AS last_day
ORDER BY finding, building
"""
"""Each finding a rule recorded, once per building it is in: through its zone's floor, the
building its transfer station serves, or the zones its air or fresh-air unit serves."""
_OPEN_CARDS = f"""
MATCH (c:{Label.INBOX_ITEM})-[:RAISED_FOR]->(f:{Label.FINDING})-[:{Rel.DETECTED_BY}]->(r:{Label.RULE})
WHERE f.status = 'open'
RETURN c.id AS card, c.building AS building, r.id AS rule, c.state AS state, c.value_basis AS basis,
       c.value_kwh AS kwh, c.value_period AS period
ORDER BY card
"""
"""Each card whose finding is still open, keyed by its building and the rule of the finding it is
raised for (a card that groups findings counts once), with its state and what it prices."""

TO_DECIDE = "new"
"""The state of a card that needs a person: nobody has decided it and no note has put it aside.
Today and Tonight count the open cards in this state as "need you"."""
_MEASURED = f"""
MATCH (i:{Label.INTERVENTION})-[:{Rel.VERIFIED_BY}]->(o:{Label.OUTCOME})
RETURN i.id AS id, i.kind AS kind, i.status AS status, i.start AS start, i.building AS building,
       COLLECT {{
         MATCH (i)-[:{Rel.APPLIED_TO}]->()<-[:{Rel.ON}|{Rel.SYMPTOM_IN}]-(f:{Label.FINDING})
         WHERE f.diagnosis IS NOT NULL AND date(f.first_seen) < i.start
         RETURN DISTINCT f.diagnosis AS cause ORDER BY cause LIMIT 100
       }} AS causes,
       o {{.id, .verdict, .verdict_reason, .simulated, .meter_kind, .unit, .saved_kwh, .saved_pct,
          .ci_low_cal, .ci_high_cal, .ci_low_cal_elec, .ci_high_cal_elec, .confidence,
          .reporting_start, .reporting_end, .saved_kwh_elec, .saved_tco2, .plant_kw_per_tr,
          .baseline_meets_g14, .fsu_68, .cv_rmse, .nmbe,
          .whole_building_saved_kwh, .whole_building_saved_pct, .whole_building_verdict}} AS outcome
ORDER BY id
"""
"""Every intervention with a measured outcome, and the causes of the findings that were on what
it was applied to before it started. The outcome keeps its M&V result, not its meter."""
_EVENTS = f"""
MATCH (e:{Label.EVENT})-[:{Rel.AFFECTS}]->(:{Label.SITE})
RETURN DISTINCT e.id AS id, e.kind AS kind, e.name AS name, e.first_day AS first_day, e.last_day AS last_day
ORDER BY id
"""
_BUILDING_METERS = f"""
MATCH (m:{Label.METER})-[:{Rel.METERS}]->(b:{Label.BUILDING})
RETURN b.id AS building, m.kind AS kind, coalesce(m.stream_id, m.id) AS stream
ORDER BY building, stream
"""
_COUNTS = "MATCH (n) RETURN count(n) AS n"
_REL_COUNTS = "MATCH ()-[r]->() RETURN count(r) AS n"


@dataclass
class SiteExtract:
    """What the portfolio takes from one site store."""

    store: Row
    site: Row
    buildings: list[Row]
    plant: list[Row]
    rules: list[Row]
    findings: list[Row]
    open_cards: list[Row]
    measured: list[Row]
    events: list[Row]
    energy: list[Row] = field(default_factory=list[Row])
    """One row per building and month: kwh, building_kwh, cooling_kwh, cooling_kwh_th, hours."""


def _rows(db: relate.Connection, statement: str) -> list[Row]:
    return [dict(row) for row in db.execute(statement).fetchall()]


def _one(rows: list[Row], what: str, store_id: str) -> Row:
    if len(rows) != 1:
        msg = f"{store_id}: expected one {what}, found {len(rows)}"
        raise ValueError(msg)
    return rows[0]


def read_site(store_id: str, bundle: Path, meters: Path) -> SiteExtract:
    """Read the aggregates of one site store (opened read-only) and its building meters."""
    if not bundle.exists():
        msg = f"{bundle} is missing: build it first (barid stores build {store_id})"
        raise FileNotFoundError(msg)
    db = relate.connect(str(bundle), read_only=True)
    try:
        store = _one(_rows(db, _BUNDLE), "Bundle", store_id)
        store |= {
            "id": store_id,
            "nodes": _rows(db, _COUNTS)[0]["n"],
            "relationships": _rows(db, _REL_COUNTS)[0]["n"],
            "fingerprint": fingerprint(db),
        }
        site = _one(_rows(db, _SITE), "Site", store_id)
        extract = SiteExtract(
            store=store,
            site=site,
            buildings=_rows(db, _BUILDINGS),
            plant=_rows(db, _PLANT),
            rules=_rows(db, _RULES),
            findings=_rows(db, _FINDINGS),
            open_cards=_rows(db, _OPEN_CARDS),
            measured=_rows(db, _MEASURED),
            events=_rows(db, _EVENTS),
        )
        building_meters = _rows(db, _BUILDING_METERS)
    finally:
        db.close()
    extract.energy = monthly_energy(building_meters, meters, str(site["tz"] or "Asia/Qatar"), store_id)
    return extract


def monthly_energy(building_meters: Sequence[Row], meters: Path, tz: str, store_id: str) -> list[Row]:
    """Electricity by building and month from the hourly meter streams.

    ``building_kwh`` is the building's electricity meter; ``cooling_kwh_th`` its chilled-water
    meter, and ``cooling_kwh`` the plant electricity that chilled water took. A building needs one
    meter of each kind: a figure from half the meters would look whole and be wrong.
    """
    streams: dict[str, tuple[str, str]] = {}
    for row in building_meters:
        streams[str(row["stream"])] = (str(row["building"]), str(row["kind"]))
    for building in {b for b, _ in streams.values()}:
        kinds = sorted(kind for b, kind in streams.values() if b == building)
        if kinds != sorted(MeterKind):
            msg = (
                f"{store_id}: building {building} has meters {kinds}, not one of each of {sorted(MeterKind)}"
            )
            raise ValueError(msg)
    frame = pd.read_parquet(meters, columns=["timestamp", "stream_id", "value"])
    stream_ids = frame["stream_id"].astype(str)
    frame = frame.loc[stream_ids.isin(list(streams))]
    hourly = pd.DataFrame(
        {
            "stream": frame["stream_id"].astype(str).to_numpy(),
            "month": pd.DatetimeIndex(frame["timestamp"]).tz_convert(tz).strftime("%Y-%m"),
            "value": frame["value"].to_numpy(dtype="float64"),
        }
    )
    sums = hourly.groupby(["stream", "month"])["value"].agg(["sum", "count"]).reset_index()
    by_month: dict[tuple[str, str], dict[str, tuple[float, int]]] = defaultdict(dict)
    for row in sums.to_dict("records"):
        building, kind = streams[str(row["stream"])]
        by_month[(building, str(row["month"]))][kind] = (float(row["sum"]), int(row["count"]))
    out: list[Row] = []
    for (building, month), by_kind in sorted(by_month.items()):
        building_kwh = by_kind[MeterKind.ELECTRICITY][0]
        cooling_kwh_th = by_kind[MeterKind.CHILLED_WATER][0]
        cooling_kwh = cooling_kwh_th * _ELEC_PER_KWH_TH
        out.append(
            {
                "building": building,
                "month": month,
                "kwh": round(building_kwh + cooling_kwh, 1),
                "building_kwh": round(building_kwh, 1),
                "cooling_kwh": round(cooling_kwh, 1),
                "cooling_kwh_th": round(cooling_kwh_th, 1),
                "hours": min(n for _, n in by_kind.values()),
            }
        )
    return out


# --- Aggregating ----------------------------------------------------------------------------------


def flagged(findings: Iterable[Row], open_cards: Iterable[Row], store_id: str) -> list[Row]:
    """One row per building and rule with findings: the FLAGGED_BY edge's properties.

    Three counts that answer different questions: ``open_findings`` is what the rule saw still
    running (a hotel's one fault on a floor is dozens of room findings); ``open_cards`` the cards
    those findings are grouped onto, one per cause; ``cards_to_decide`` the open cards that still
    need a person (state ``new``: not decided, not put aside by a note), as Today and Tonight
    count them. ``open_kwh_per_year`` sums the open findings' cards that price a year's
    electricity; a card with no estimate, or one priced over a past window, adds nothing, and
    ``open_cards`` still counts it. It is null when no open card is priced, which is not zero.
    """
    tally: dict[tuple[str, str], Row] = {}
    for f in findings:
        key = (str(f["building"]), str(f["rule"]))
        row = tally.setdefault(
            key,
            {"ids": set[str](), "open": set[str](), "first_day": f["first_day"], "last_day": f["last_day"]},
        )
        row["ids"].add(f["finding"])
        if f["status"] == "open":
            row["open"].add(f["finding"])
        row["first_day"] = min(row["first_day"], f["first_day"])
        row["last_day"] = max(row["last_day"], f["last_day"])
    cards: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for card in open_cards:
        key = (str(card["building"]), str(card["rule"]))
        if key not in tally:
            msg = f"{store_id}: card {card['card']} is open for {key}, where the rule found nothing"
            raise ValueError(msg)
        cards[key].append(card)
    out: list[Row] = []
    for (building, rule), row in sorted(tally.items()):
        priced = [
            float(c["kwh"])
            for c in cards[(building, rule)]
            if c["basis"] == "estimate"
            and c["kwh"] is not None
            and str(c["period"] or "").startswith(PER_YEAR)
        ]
        out.append(
            {
                "src": building,
                "dst": rule,
                "props": {
                    "findings": len(row["ids"]),
                    "open_findings": len(row["open"]),
                    "first_day": row["first_day"],
                    "last_day": row["last_day"],
                    "open_cards": len(cards[(building, rule)]),
                    "cards_to_decide": sum(1 for c in cards[(building, rule)] if c["state"] == TO_DECIDE),
                    "open_kwh_per_year": round(sum(priced), 1) if priced else None,
                },
            }
        )
    return out


def _months(first: dt.date, last: dt.date) -> list[str]:
    months: list[str] = []
    year, month = first.year, first.month
    while (year, month) <= (last.year, last.month):
        months.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


def _month_row(month: str) -> Row:
    year, number = (int(part) for part in month.split("-"))
    first = dt.date(year, number, 1)
    following = dt.date(year + 1, 1, 1) if number == 12 else dt.date(year, number + 1, 1)
    return {"id": month, "first_day": first, "days": (following - first).days}


def _shared(rows: Iterable[Row], kind: str) -> list[Row]:
    """Rows of a thing several sites share (a rule, an event), once each; sites must agree on it."""
    seen: dict[str, Row] = {}
    for row in rows:
        known = seen.setdefault(str(row["id"]), row)
        if known != row:
            msg = f"the site stores disagree on {kind} {row['id']}: {known} and {row}"
            raise ValueError(msg)
    return [seen[key] for key in sorted(seen)]


# --- Writing --------------------------------------------------------------------------------------


def _merge(db: relate.Connection, label: str, rows: Sequence[Mapping[str, Any]]) -> int:
    if rows:
        db.execute(
            f"UNWIND $rows AS r MERGE (n:`{label}` {{id: r.id}}) SET n += r", {"rows": list(rows)}
        ).consume()
    return len(rows)


def _link(
    db: relate.Connection, rel: str, source: str, target: str, rows: Sequence[Mapping[str, Any]]
) -> int:
    """MERGE ``rel`` edges between existing nodes; every row must find both ends."""
    if not rows:
        return 0
    statement = (
        f"UNWIND $rows AS r MATCH (a:`{source}` {{id: r.src}}), (b:`{target}` {{id: r.dst}}) "
        f"MERGE (a)-[e:`{rel}`]->(b) SET e += coalesce(r.props, {{}}) RETURN count(e) AS n"
    )
    written = int(db.execute(statement, {"rows": list(rows)}).fetchall()[0]["n"])
    if written != len(rows):
        msg = f"{rel}: {len(rows) - written} of {len(rows)} edges found no {source} or {target} to join"
        raise ValueError(msg)
    return written


def _pairs(rows: Iterable[tuple[str, str]]) -> list[Row]:
    return [{"src": src, "dst": dst} for src, dst in sorted(set(rows))]


def _clean(row: Mapping[str, Any]) -> Row:
    return {key: value for key, value in row.items() if value is not None}


def write_portfolio(db: relate.Connection, sites: Sequence[SiteExtract]) -> None:
    """Write the aggregates of ``sites`` into ``db``, which holds the portfolio graph type."""
    months = sorted({e["month"] for s in sites for e in s.energy})
    _merge(db, PortfolioLabel.MONTH, [_month_row(m) for m in months])
    rules = _shared((r for s in sites for r in s.rules), "rule")
    _merge(db, Label.RULE, [_clean(r) for r in rules])
    events = _shared((e for s in sites for e in s.events), "event")
    _merge(db, Label.EVENT, [_clean(e) for e in events])
    _link(
        db,
        PortfolioRel.DURING,
        Label.EVENT,
        PortfolioLabel.MONTH,
        _pairs(
            (e["id"], m) for e in events for m in _months(e["first_day"], e["last_day"]) if m in set(months)
        ),
    )
    causes = sorted({str(f["cause"]) for s in sites for f in s.findings if f["cause"]})
    _merge(db, PortfolioLabel.CAUSE, [{"id": c} for c in causes])
    _link(
        db,
        PortfolioRel.DIAGNOSES,
        Label.RULE,
        PortfolioLabel.CAUSE,
        _pairs((f["rule"], f["cause"]) for s in sites for f in s.findings if f["cause"]),
    )
    for s in sites:
        _write_site(db, s)


def _write_site(db: relate.Connection, s: SiteExtract) -> None:
    site_id = str(s.site["id"])
    _merge(db, PortfolioLabel.SITE_STORE, [_clean(s.store)])
    site = {
        **_clean(s.site),
        "simulated": bool(s.site["simulated"]),
        "plant_kw_per_tr": DEFAULT_FACTORS.plant_kw_per_tr,
    }
    _merge(db, Label.SITE, [site])
    _link(
        db,
        PortfolioRel.DETAILED_IN,
        Label.SITE,
        PortfolioLabel.SITE_STORE,
        [{"src": site_id, "dst": s.store["id"]}],
    )
    _merge(db, Label.BUILDING, [_clean(b) for b in s.buildings])
    _link(db, Rel.LOCATED_AT, Label.BUILDING, Label.SITE, _pairs((b["id"], site_id) for b in s.buildings))
    plants = {
        p["plant"]: {"id": p["plant"], "name": p["plant_name"], "capacity_tr": p["capacity_tr"]}
        for p in s.plant
    }
    _merge(db, Label.COOLING_PLANT, [_clean(p) for p in plants.values()])
    _merge(db, Label.ETS, [_clean({"id": p["ets"], "contracted_tr": p["contracted_tr"]}) for p in s.plant])
    _link(
        db, Rel.SUPPLIES_ETS, Label.COOLING_PLANT, Label.ETS, _pairs((p["plant"], p["ets"]) for p in s.plant)
    )
    _link(
        db, Rel.SERVES_BUILDING, Label.ETS, Label.BUILDING, _pairs((p["ets"], p["building"]) for p in s.plant)
    )
    _link(db, PortfolioRel.RUNS, Label.SITE, Label.RULE, _pairs((site_id, r["id"]) for r in s.rules))
    _link(db, PortfolioRel.FLAGGED_BY, Label.BUILDING, Label.RULE, flagged(s.findings, s.open_cards, site_id))
    _link(
        db,
        PortfolioRel.USED,
        Label.BUILDING,
        PortfolioLabel.MONTH,
        [
            {
                "src": e["building"],
                "dst": e["month"],
                "props": {k: v for k, v in e.items() if k not in ("building", "month")},
            }
            for e in s.energy
        ],
    )
    _link(db, Rel.AFFECTS, Label.EVENT, Label.SITE, _pairs((e["id"], site_id) for e in s.events))
    for m in s.measured:
        if not m["building"]:
            msg = f"{site_id}: intervention {m['id']} was measured but names no building"
            raise ValueError(msg)
    _merge(
        db,
        Label.INTERVENTION,
        [
            _clean({"id": m["id"], "kind": m["kind"], "status": m["status"], "start": m["start"]})
            for m in s.measured
        ],
    )
    _merge(db, PortfolioLabel.MEASURED_OUTCOME, [_clean(cast("Row", m["outcome"])) for m in s.measured])
    _link(
        db,
        Rel.APPLIED_TO,
        Label.INTERVENTION,
        Label.BUILDING,
        _pairs((m["id"], m["building"]) for m in s.measured),
    )
    _link(
        db,
        Rel.VERIFIED_BY,
        Label.INTERVENTION,
        PortfolioLabel.MEASURED_OUTCOME,
        _pairs((m["id"], m["outcome"]["id"]) for m in s.measured),
    )
    _link(
        db,
        PortfolioRel.ADDRESSES,
        Label.INTERVENTION,
        PortfolioLabel.CAUSE,
        _pairs((m["id"], c) for m in s.measured for c in m["causes"]),
    )


def build_portfolio_store(ctx: BuildContext) -> dict[str, int]:
    """Builder: add up the committed site stores into ``ctx.work_dir``; returns nodes by label."""
    sites = [
        read_site(
            sid, bundle_path(ctx.root, sid), ctx.root / "stores" / "timeseries" / sid / "meters.parquet"
        )
        for sid in SITE_STORES
    ]
    db = open_store(ctx.work_dir, schema=False)
    try:
        apply_portfolio_schema(db)
        write_portfolio(db, sites)
        stamp_labels(db)
        return contents(db)["nodes"]
    finally:
        db.close()


# --- What a store holds -------------------------------------------------------------------------


def contents(db: relate.Connection) -> dict[str, dict[str, int]]:
    """Nodes by primary label and relationships by type, each sorted by name."""
    nodes = db.execute(
        "MATCH (n) RETURN coalesce(n.primary_label, 'unlabelled') AS k, count(n) AS n ORDER BY k"
    ).fetchall()
    rels = db.execute("MATCH ()-[r]->() RETURN type(r) AS k, count(r) AS n ORDER BY k").fetchall()
    return {
        "nodes": {str(r["k"]): int(r["n"]) for r in nodes},
        "relationships": {str(r["k"]): int(r["n"]) for r in rels},
    }


def fingerprint(db: relate.Connection, *, without: Iterable[str] = ()) -> str:
    """A content digest of a store: every node's labels and properties, every relationship's
    type, ends and properties, in a canonical order. Nodes with a label in ``without`` (and their
    relationships) are left out: a working store has no ``Bundle`` until it is packaged.

    A ``.rl`` file is not byte-for-byte reproducible, so two builds of the same graph differ as
    files; their fingerprints are equal. Values are compared as JSON text, so a date and its ISO
    string are the same value: a copy read back from a remote that keeps dates as strings still
    matches. Nodes are named by ``id``; a store whose relationships join nodes without one cannot
    be told apart this way, and no Barid store has such a node.
    """
    skip = {"skip": sorted(without)}
    nodes = db.execute(
        "MATCH (n) WHERE none(l IN labels(n) WHERE l IN $skip) "
        "RETURN labels(n) AS labels, properties(n) AS props",
        skip,
    ).fetchall()
    rels = db.execute(
        "MATCH (a)-[r]->(b) WHERE none(l IN labels(a) + labels(b) WHERE l IN $skip) "
        "RETURN type(r) AS type, a.id AS a, b.id AS b, properties(r) AS props",
        skip,
    ).fetchall()
    lines = sorted(
        [_canonical({"labels": sorted(r["labels"]), "props": r["props"]}) for r in nodes]
        + [_canonical({"type": r["type"], "a": r["a"], "b": r["b"], "props": r["props"]}) for r in rels]
    )
    digest = hashlib.sha256()
    for line in lines:
        digest.update(line.encode())
        digest.update(b"\n")
    return f"sha256:{digest.hexdigest()}"


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
