"""The what-if preview: what the twin says a card's fix would do, before anyone approves it.

For a card, a work order or one of the twin's own interventions, the preview reads from the graph
what the fix is and where it acts (the card through ``agent_inbox``, the zones its unit serves
through ``agent_affected``, an intervention's window and meter through ``mv_outcomes``), steps
the twin over a stated window with and without the fix (:mod:`barid.live.whatif_twin`) and
returns:

- the electricity the fix would avoid over the window, kWh, with the range the year's weather
  moves it over (chilled water at the plant's kW/TR, :func:`barid.mv.impact.impact`, plus the
  buildings' own electricity);
- the hours each zone in the scope leaves its comfort band while occupied, before and after
  (and, in hotel guest rooms, the hours above the GRMS humidity cap);
- the comfort guard's verdict: a fix that leaves an occupied zone outside its band for more than
  the allowance, and for materially more hours than before, is refused, naming the rooms and the
  hours it adds most.

A card's window is the 365 days to the store's last day, with the card's problem carrying on
through it while its finding is open: the figure is comparable with the card's kWh a year. An
intervention's window is its M&V reporting period, previewed as on the day before it was applied,
so it can be set against what M&V then measured.

A preview is a simulation. It is labelled "twin preview" wherever it appears and is never written
as an Outcome: an Outcome is measured on a meter after the fact (:mod:`barid.mv`). The store keeps
each preview as a ``TwinPreview`` node that ``PREVIEWS`` its card or intervention, so what the twin
said before a decision stays a query (``agent_whatif_preview``).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import relate
from rich.table import Table

from barid.agent.horizon import store_horizon
from barid.catalog import Catalog
from barid.live import whatif_twin
from barid.live.whatif_twin import CampusTwin, Fix, HotelTwin, NotModelledError, TwinAnswer, ZoneComfort
from barid.mv.impact import DEFAULT_FACTORS, MeterKind, impact
from barid.paths import repo_root
from barid.schema import Label, Rel
from barid.store import open_store, transaction
from barid.store import run as run_query
from barid.twin import simulate as campus_simulate
from barid.twin.hotel import grms as hotel_grms
from barid.twin.hotel import simulate as hotel_simulate
from barid.twin.hotel.scenario import load_hotel_scenario
from barid.twin.scenario import load_scenario

if TYPE_CHECKING:
    from barid.stores.registry import BuildContext

__all__ = [
    "CACHE",
    "COMFORT_ALLOWANCE",
    "LABEL",
    "MATERIAL_CHANGE",
    "REMEDIES",
    "STORES",
    "WINDOW_DAYS",
    "Plan",
    "PreviewRun",
    "Remedy",
    "Site",
    "StorePreviewer",
    "as_site",
    "describe",
    "load_twin",
    "node_properties",
    "plan_targets",
    "summary",
    "write_campus_previews",
    "write_hotel_previews",
    "write_previews",
]

Site = Literal["campus", "hotel"]
Verdict = Literal["pass", "refused", "no_change", "not_modelled"]

LABEL = "twin preview"
METHOD = "barid what-if 1"
"""Bumped whenever what a preview computes changes, with the code digest a cache key part."""
WINDOW_DAYS = 365
COMFORT_ALLOWANCE = 0.03
"""Share of a room's occupied hours it may spend outside its band: EN 16798-1:2019 (and EN 15251
before it) accept a room outside its comfort range for 3 % of occupied hours."""
MATERIAL_CHANGE = 0.01
"""Hours a fix must add, as a share of the zone's hours, to count against it: the standard
states its allowance in whole percent, so a smaller change is below what it can judge."""
CACHE = Path("data") / "processed" / "whatif"
"""Where previews are cached, by the digest of their inputs (git-ignored)."""
STORES: dict[Site, str] = {"campus": "qa-doh-campus.rl", "hotel": "qa-doh-hotel.rl"}
_MODULES = (whatif_twin, campus_simulate, hotel_simulate, hotel_grms)


def as_site(name: str) -> Site:
    """``campus`` or ``hotel``, checked."""
    if name == "campus":
        return "campus"
    if name == "hotel":
        return "hotel"
    msg = f"a site is campus or hotel, not {name!r}"
    raise ValueError(msg)


@dataclass(frozen=True)
class Remedy:
    """What the twin does for a card's rule: the deviations it ends on the scope, and how."""

    name: str
    kinds: frozenset[str]
    words: str
    standby: bool = False
    unit_scope: bool = False
    """The fix acts on a unit: every zone the unit serves is in scope, not only the card's."""


def _remedy(name: str, kinds: set[str], words: str, **kw: bool) -> Remedy:
    return Remedy(name, frozenset(kinds), words, **kw)


_STANDBY = _remedy(
    "zone_standby",
    {"overcooling_unscheduled_rooms"},
    "zones at the occupied set point while people are due, at the campus standby otherwise",
    standby=True,
)
REMEDIES: dict[str, Remedy] = {
    "zone_overcooled_unscheduled": _STANDBY,
    "zone_too_cold": _STANDBY,
    "ahu_cooling_on_weekend": _remedy(
        "restore_schedule", {"ahu_after_hours_operation"}, "the unit back on its schedule", unit_scope=True
    ),
    "ahu_cooling_ramadan_offhours": _remedy(
        "restore_schedule", {"ramadan_schedule_not_updated"}, "the Ramadan schedule loaded", unit_scope=True
    ),
    "ahu_sat_high_cooling_saturated": _remedy(
        "restore_capacity",
        {"ahu_cooling_capacity_fault"},
        "the cooling coil at full capacity",
        unit_scope=True,
    ),
    "ets_low_delta_t": _remedy(
        "restore_delta_t", {"low_delta_t"}, "the transfer station at its design delta-T"
    ),
    "guest_room_rented_setback": _remedy(
        "restore_rented_setback",
        {"rented_setback_delay"},
        "rented rooms set back on time once the guest is out",
    ),
    "guest_room_unrented_setback": _remedy(
        "restore_pms_link", {"pms_link_down"}, "the PMS link restored, so unsold rooms set back"
    ),
    "guest_room_door_open_cooling": _remedy(
        "restore_door_interlock", {"door_interlock_failed"}, "the balcony door interlock stopping the cooling"
    ),
    "guest_room_humidity_high": _remedy(
        "restore_dehumidify", {"dehumidify_disabled"}, "the GRMS humidity guard enabled"
    ),
    "mau_reduction_lost": _remedy(
        "restore_night_reduction",
        {"night_air_reduction_lost"},
        "the corridor fresh air reduced at night again",
    ),
    "function_space_unbooked_cooling": _remedy(
        "restore_schedule", {"ballroom_schedule_override"}, "the function room cooled for its bookings only"
    ),
    "ahu_simultaneous_heating_cooling": _remedy(
        "repair_heating_valve", {"stuck_heating_valve"}, "the heating valve closing while the unit cools"
    ),
}
"""The twin's remedy for each rule that raises a card; a rule missing here is not modelled."""


@dataclass(frozen=True)
class Plan:
    """One preview to make: a target the graph names, and what the twin is asked to simulate."""

    site: Site
    target: str
    target_label: Literal["InboxItem", "Intervention"]
    title: str
    remedy: str
    words: str
    fix: Fix | None
    reason: str = ""
    """Why the twin cannot simulate it, when ``fix`` is None."""
    last_seen: str | None = None
    measured: Mapping[str, Any] | None = None
    """For an intervention: what M&V measured, to set the preview against."""


# --------------------------------------------------------------------------- the graph's side


def _date(value: object) -> dt.date:
    return dt.date.fromisoformat(str(value)[:10])


def _affected_zones(
    db: relate.Connection, catalog: Catalog, entity: str, window: tuple[dt.date, dt.date]
) -> list[str]:
    rows = run_query(
        db,
        catalog.get("agent_affected"),
        {"id": entity, "since": window[0].isoformat(), "until": window[1].isoformat(), "limit": 500},
    )
    return [str(r["id"]) for r in rows if r["direction"] == "downstream" and r["label"] == Label.ZONE]


def _horizon(db: relate.Connection, catalog: Catalog) -> dt.date:
    found = store_horizon(db, catalog)
    if found is None:
        msg = "the store has no dated readings, so a preview has no window"
        raise LookupError(msg)
    return found.last_day


def _card_plan(
    db: relate.Connection, catalog: Catalog, site: Site, card: Mapping[str, Any], as_of: dt.date
) -> Plan:
    finding: Mapping[str, Any] = card.get("finding") or {}
    where: Mapping[str, Any] = card.get("where") or {}
    rule = str(finding.get("rule") or "")
    remedy = REMEDIES.get(rule)
    title = str(card.get("title") or card["id"])
    last_seen = str(finding["last_seen"])[:10] if finding.get("last_seen") else None
    if remedy is None:
        return Plan(
            site, str(card["id"]), "InboxItem", title, "none", "", None,
            reason=f"the twin has no remedy for {rule or 'this card'}", last_seen=last_seen,
        )  # fmt: skip
    window = (as_of - dt.timedelta(days=WINDOW_DAYS - 1), as_of)
    unit = where.get("unit")
    zones = [str(z) for z in where.get("zones") or ([where["zone"]] if where.get("zone") else [])]
    if unit and (remedy.unit_scope or not zones):
        zones += [z for z in _affected_zones(db, catalog, str(unit), window) if z not in zones]
    acts_on = {str(v) for v in (unit, where.get("building"), *zones, *(where.get("floors") or ())) if v}
    fix = Fix(
        window=window,
        as_of=as_of,
        zones=tuple(zones),
        acts_on=frozenset(acts_on),
        kinds=remedy.kinds,
        carry_on=finding.get("status") == "open",
        standby=remedy.standby,
    )
    return Plan(
        site, str(card["id"]), "InboxItem", title, remedy.name, remedy.words, fix, last_seen=last_seen
    )


def _intervention_plan(site: Site, row: Mapping[str, Any]) -> Plan:
    start, end = _date(row["reporting_start"]), _date(row["reporting_end"])
    applied = [str(e) for e in row.get("applied_to") or ()]
    fix = Fix(
        window=(start, end),
        as_of=start - dt.timedelta(days=1),
        zones=tuple(applied),
        acts_on=frozenset(applied),
        intervention=str(row["intervention"]),
        meter=str(row["meter"]) if row.get("meter") else None,
    )
    measured = {
        "meter": row.get("meter"),
        "unit": row.get("unit"),
        "saved_kwh": row.get("saved_kwh"),
        "ci_low": row.get("ci_low"),
        "ci_high": row.get("ci_high"),
        "confidence": row.get("confidence"),
        "saved_kwh_elec": row.get("saved_kwh_elec"),
        "verdict": row.get("verdict"),
    }
    return Plan(
        site,
        str(row["intervention"]),
        "Intervention",
        str(row.get("action") or row["intervention"]),
        "intervention",
        "the intervention as the twin applies it",
        fix,
        measured=measured,
    )


def plan_targets(
    db: relate.Connection, catalog: Catalog, site: Site, target: str | None = None
) -> list[Plan]:
    """The previews ``target`` asks for (a card, a work order's cards, or an intervention M&V
    measured); every open card and measured intervention of the store when ``target`` is None."""
    as_of = _horizon(db, catalog)
    cards = [dict(r) for r in run_query(db, catalog.get("agent_inbox"), {"building": None, "limit": 1000})]
    measured = [dict(r) for r in run_query(db, catalog.get("mv_outcomes"), {"limit": 100})]
    if target is None:
        chosen = [c for c in cards if c.get("state") == "new"]
        return [_card_plan(db, catalog, site, c, as_of) for c in chosen] + [
            _intervention_plan(site, m) for m in sorted(measured, key=lambda m: str(m["intervention"]))
        ]
    picked = [c for c in cards if target in {c["id"], c.get("work_order"), c.get("work_order_shown")}]
    if picked:
        return [_card_plan(db, catalog, site, c, as_of) for c in picked]
    found = [m for m in measured if m["intervention"] == target]
    if found:
        return [_intervention_plan(site, found[0])]
    msg = f"{target}: no card, work order or measured intervention with that id in this store"
    raise LookupError(msg)


def _room_names(
    db: relate.Connection, catalog: Catalog, zone: str, window: tuple[dt.date, dt.date]
) -> list[str]:
    rows = run_query(
        db,
        catalog.get("agent_affected"),
        {"id": zone, "since": window[0].isoformat(), "until": window[1].isoformat(), "limit": 100},
    )
    return [
        str(r["name"] or r["id"])
        for r in rows
        if r["direction"] == "downstream" and r["label"] in {"Room", "GuestRoom"}
    ]


# --------------------------------------------------------------------------- the twin's side


_TWINS: dict[tuple[Site, Path], CampusTwin | HotelTwin] = {}
_INPUTS: dict[tuple[Site, Path], str] = {}


def _weather_path(site: Site, root: Path) -> Path:
    scenario_id = load_scenario().id if site == "campus" else load_hotel_scenario().id
    return root / "stores" / "timeseries" / scenario_id / "weather.parquet"


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _inputs_digest(site: Site, root: Path) -> str:
    """Digest of everything a preview depends on besides its plan: the twin's scenario, its
    weather, and the code that steps it."""
    key = (site, root)
    if key not in _INPUTS:
        scenario = load_scenario() if site == "campus" else load_hotel_scenario()
        parts = [METHOD, scenario.model_dump_json(), _file_digest(_weather_path(site, root))]
        parts += [_file_digest(Path(str(m.__file__))) for m in _MODULES]
        parts.append(_file_digest(Path(__file__)))
        _INPUTS[key] = hashlib.sha256("\n".join(parts).encode()).hexdigest()
    return _INPUTS[key]


def load_twin(site: Site, root: Path) -> CampusTwin | HotelTwin:
    """The site's twin as its store was built, prepared once per process."""
    key = (site, root)
    if key not in _TWINS:
        path = _weather_path(site, root)
        _TWINS[key] = CampusTwin.load(path) if site == "campus" else HotelTwin.load(path)
    return _TWINS[key]


_ANSWERS: dict[str, TwinAnswer] = {}


def _answer(site: Site, root: Path, fix: Fix) -> TwinAnswer:
    """The twin's answer to one fix, once per process: cards that ask for the same fix share it."""
    key = json.dumps([site, str(root), fix.as_json()], sort_keys=True, default=str)
    if key not in _ANSWERS:
        _ANSWERS[key] = load_twin(site, root).answer(fix)
    return _ANSWERS[key]


# --------------------------------------------------------------------------- the preview


def _kwh(thermal: float, building: float) -> float:
    return impact(thermal, MeterKind.CHILLED_WATER).saved_kwh_elec + building


def _zone_row(z: ZoneComfort) -> dict[str, Any]:
    row: dict[str, Any] = {
        "zone": z.zone,
        "occupied_hours": z.occupied_hours,
        "out_before": z.out_before,
        "out_after": z.out_after,
        "warm_before": z.warm_before,
        "cold_before": z.cold_before,
        "warm_after": z.warm_after,
        "cold_after": z.cold_after,
    }
    if z.humid_before is not None:
        row |= {"humid_before": z.humid_before, "humid_after": z.humid_after}
    if z.when:
        row["when"] = list(z.when)
    return row


def _worse(z: ZoneComfort) -> bool:
    """The fix leaves the zone past the allowance and adds a material share of hours to it
    (temperature while occupied; humidity above the cap at any hour)."""
    temperature = (
        z.out_after - z.out_before > MATERIAL_CHANGE * z.occupied_hours
        and z.out_after > COMFORT_ALLOWANCE * z.occupied_hours
    )
    humidity = (
        z.humid_after is not None
        and z.humid_before is not None
        and z.humid_after - z.humid_before > MATERIAL_CHANGE * z.hours
        and z.humid_after > COMFORT_ALLOWANCE * z.hours
    )
    return temperature or humidity


def _guard(
    comfort: Sequence[ZoneComfort], names: Callable[[str], list[str]]
) -> tuple[Verdict, str, list[dict[str, Any]]]:
    worse: list[dict[str, Any]] = [{**_zone_row(z), "rooms": names(z.zone)} for z in comfort if _worse(z)]
    if not worse:
        return "pass", "", []
    shown: list[str] = []
    for w in worse[:3]:
        place = ", ".join(w["rooms"][:3]) or w["zone"]
        when = f" (most at {', '.join(w['when'])})" if w.get("when") else ""
        if w["out_after"] - w["out_before"] > MATERIAL_CHANGE * w["occupied_hours"]:
            shown.append(
                f"{place} out of band {w['out_before']} h before and {w['out_after']} h after, "
                f"while occupied{when}"
            )
        else:
            shown.append(
                f"{place} above the humidity cap {w['humid_before']} h before and {w['humid_after']} h after"
                + when
            )
    more = f"; and {len(worse) - 3} more" if len(worse) > 3 else ""
    return "refused", "Refused by the comfort guard: " + "; ".join(shown) + more + ".", worse


def _assemble(
    plan: Plan, answer: TwinAnswer | None, reason: str, names: Callable[[str], list[str]]
) -> dict[str, Any]:
    fix = plan.fix
    body: dict[str, Any] = {
        "kind": LABEL,
        "simulated": True,
        "site": plan.site,
        "target": plan.target,
        "target_label": plan.target_label,
        "title": plan.title,
        "remedy": plan.remedy,
        "remedy_text": plan.words,
        "method": METHOD,
    }
    if fix is not None:
        body |= {
            "as_of": fix.as_of.isoformat(),
            "window": {
                "start": fix.window[0].isoformat(),
                "end": fix.window[1].isoformat(),
                "days": (fix.window[1] - fix.window[0]).days + 1,
            },
            "problem": "carries on through the window" if fix.carry_on else "as the twin has it",
            "scope": {"zones": list(fix.zones)},
        }
    verdict: Verdict
    if answer is None or fix is None:
        verdict = "not_modelled"
    elif not answer.changed:
        verdict = "no_change"
        body["in_force"] = list(answer.in_force)
        parts = ["The twin holds nothing in the window that this fix would change"]
        if answer.in_force:
            parts.append(f"already in force on the scope: {', '.join(answer.in_force)}")
        if plan.last_seen and not fix.carry_on:
            parts.append(f"the problem was last seen on {plan.last_seen}")
        reason = "; ".join(parts) + "."
    else:
        verdict, reason, worse = _guard(answer.comfort, names)
        by_weather: list[dict[str, Any]] = [
            {
                "weather": d.weather,
                "kwh": round(_kwh(d.chilled_water_kwh_th, d.building_kwh), 1),
                "kwh_th": round(d.chilled_water_kwh_th, 1),
                "building_kwh": round(d.building_kwh, 1),
                **({"meter_kwh_th": round(d.meter_kwh_th, 1)} if d.meter_kwh_th is not None else {}),
            }
            for d in answer.deltas
        ]
        kwh = [w["kwh"] for w in by_weather]
        central = by_weather[0]
        body |= {
            "kwh": central["kwh"],
            "kwh_low": min(kwh),
            "kwh_high": max(kwh),
            "kwh_th": central["kwh_th"],
            "building_kwh": central["building_kwh"],
            "tco2": round(central["kwh"] * DEFAULT_FACTORS.grid_kgco2_per_kwh / 1000.0, 2),
            "by_weather": by_weather,
            "weather": _weather_note(fix.as_of, answer),
            "comfort": _comfort_summary(answer),
            "refused_rooms": worse,
            "in_force": list(answer.in_force),
            "runs": answer.runs,
        }
        if verdict == "pass":
            reason = _pass_reason(answer, central["kwh"])
    body |= {"verdict": verdict, "reason": reason}
    if plan.measured is not None:
        body["measured"] = dict(plan.measured)
    return body


def _weather_note(as_of: dt.date, answer: TwinAnswer) -> dict[str, Any]:
    note: dict[str, Any] = {
        "central": f"each day's own weather up to {as_of.isoformat()}, else the same day a year earlier",
        "range": "the same pair on the mildest and on the hottest of each month the record holds by then",
        **answer.weather,
    }
    if answer.weather.get("mild") == answer.weather.get("hot"):
        note["range"] = "the record held one year of each month by then, so the range has no other year in it"
    return note


def _comfort_summary(answer: TwinAnswer) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "band_k": list(whatif_twin.comfort_band()),
        "allowance": COMFORT_ALLOWANCE,
        "material_change": MATERIAL_CHANGE,
        "zones": len(answer.comfort),
        "occupied_hours": sum(z.occupied_hours for z in answer.comfort),
        "hours_out_before": sum(z.out_before for z in answer.comfort),
        "hours_out_after": sum(z.out_after for z in answer.comfort),
        "rows": [
            _zone_row(z)
            for z in answer.comfort
            if z.out_before or z.out_after or z.humid_before or z.humid_after
        ],
    }
    if answer.humidity_cap_pct is not None:
        summary["humidity_cap_pct"] = answer.humidity_cap_pct
        summary["humid_before"] = sum(z.humid_before or 0 for z in answer.comfort)
        summary["humid_after"] = sum(z.humid_after or 0 for z in answer.comfort)
    return summary


def _pass_reason(answer: TwinAnswer, kwh: float) -> str:
    before = sum(z.out_before for z in answer.comfort)
    after = sum(z.out_after for z in answer.comfort)
    comfort = (
        "no occupied zone in the scope leaves its comfort band"
        if before == after == 0
        else f"occupied hours out of band across the scope, {before} before and {after} after, "
        "and no zone is left past the 3 % allowance with more than 1 % added"
    )
    energy = f"it uses {-kwh:,.0f} kWh more than it saves" if kwh < 0 else "it saves energy"
    return f"Passes the comfort guard: {comfort}; {energy}."


@dataclass
class PreviewRun:
    """A preview and how it was made (not part of the preview: the seconds vary run to run)."""

    preview: dict[str, Any]
    seconds: float
    cached: bool


@dataclass
class StorePreviewer:
    """Previews on one store: the graph says what to simulate, the twin simulates it.

    Implements the agent's :class:`barid.agent.tools.Previewer` seam, so the assistant can ask
    for a preview without importing the simulator.
    """

    site: Site
    store: Path
    root: Path = field(default_factory=repo_root)
    cache_dir: Path | None = None
    _memory: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])

    def preview(self, target: str, *, site: str | None = None) -> list[dict[str, Any]]:
        """The previews for ``target`` (the agent's seam): JSON-ready dicts."""
        if site is not None and site != self.site:
            msg = f"this previewer serves the {self.site}, not {site}"
            raise LookupError(msg)
        return [r.preview for r in self.runs(target)]

    def runs(self, target: str | None = None) -> list[PreviewRun]:
        """Every preview ``target`` asks for (all open cards and measured interventions if None)."""
        db = open_store(self.store, read_only=True)
        try:
            catalog = Catalog.load(self.root / "queries")
            return [self.run(db, catalog, plan) for plan in plan_targets(db, catalog, self.site, target)]
        finally:
            db.close()

    def run(self, db: relate.Connection, catalog: Catalog, plan: Plan) -> PreviewRun:
        started = time.perf_counter()
        key = self._key(plan)
        cached = self._read(key)
        if cached is not None:
            return PreviewRun(cached, time.perf_counter() - started, cached=True)
        answer: TwinAnswer | None = None
        reason = plan.reason
        if plan.fix is not None:
            try:
                answer = _answer(self.site, self.root, plan.fix)
            except NotModelledError as err:
                reason = f"The twin cannot simulate this fix: {err}."
        window = plan.fix.window if plan.fix else (dt.date.min, dt.date.max)
        preview = _assemble(plan, answer, reason, lambda zone: _room_names(db, catalog, zone, window))
        preview["digest"] = "sha256:" + key
        preview["id"] = "TP-" + hashlib.sha256(f"{plan.target}|{key}".encode()).hexdigest()[:12]
        self._write(key, preview)
        return PreviewRun(preview, time.perf_counter() - started, cached=False)

    def _key(self, plan: Plan) -> str:
        parts = {
            "inputs": _inputs_digest(self.site, self.root),
            "target": plan.target,
            "title": plan.title,
            "remedy": plan.remedy,
            "fix": None if plan.fix is None else plan.fix.as_json(),
            "reason": plan.reason,
            "last_seen": plan.last_seen,
            "measured": plan.measured,
        }
        return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()

    def _read(self, key: str) -> dict[str, Any] | None:
        if key in self._memory:
            return self._memory[key]
        if self.cache_dir is not None:
            path = self.cache_dir / f"{key}.json"
            if path.exists():
                found: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
                self._memory[key] = found
                return found
        return None

    def _write(self, key: str, preview: dict[str, Any]) -> None:
        self._memory[key] = preview
        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            (self.cache_dir / f"{key}.json").write_text(json.dumps(preview, sort_keys=True), encoding="utf-8")


def _kwh_text(value: float) -> str:
    return f"{value:,.0f} kWh" if value >= 0 else f"{-value:,.0f} kWh more used"


def describe(preview: Mapping[str, Any], *, seconds: float | None = None, cached: bool = False) -> Table:
    """A short table of one preview for the terminal, labelled a twin preview."""
    table = Table(
        title=f"Twin preview (simulated): {preview['target']}",
        title_justify="left",
        show_header=False,
        box=None,
        padding=(0, 2, 0, 0),
    )
    table.add_column(style="bold")
    table.add_column(overflow="fold")
    table.add_row("Card", str(preview["title"]))
    table.add_row("Fix", str(preview.get("remedy_text") or preview["remedy"]))
    window = preview.get("window")
    if window:
        table.add_row(
            "Window",
            f"{window['start']} to {window['end']} ({window['days']} days), as known on {preview['as_of']}; "
            f"the problem {preview['problem']}",
        )
    if preview.get("kwh") is not None:
        table.add_row(
            "Electricity",
            f"{_kwh_text(preview['kwh'])} over the window "
            f"({preview['kwh_low']:,.0f} to {preview['kwh_high']:,.0f} across the weather runs); "
            f"chilled water {preview['kwh_th']:,.0f} kWh_th, building {preview['building_kwh']:,.0f} kWh",
        )
        comfort = preview["comfort"]
        line = (
            f"occupied hours out of band {comfort['hours_out_before']} before, "
            f"{comfort['hours_out_after']} after, in {comfort['zones']} zones"
        )
        if "humid_before" in comfort:
            line += f"; hours above {comfort['humidity_cap_pct']:.0f} % RH {comfort['humid_before']} before, "
            line += f"{comfort['humid_after']} after"
        table.add_row("Comfort", line)
    if preview.get("measured"):
        m = preview["measured"]
        table.add_row(
            "Measured",
            f"M&V on {m['meter']}: {m['saved_kwh']:,.0f} {m['unit']} "
            f"({m['ci_low']:,.0f} to {m['ci_high']:,.0f})",
        )
    colour = {"pass": "green", "refused": "red"}.get(str(preview["verdict"]), "yellow")
    table.add_row("Guard", f"[{colour}]{str(preview['verdict']).replace('_', ' ')}[/]: {preview['reason']}")
    if seconds is not None:
        table.add_row(
            "Computed", "from the cache" if cached else f"{seconds:.1f} s, {preview.get('runs', 0)} runs"
        )
    return table


def summary(site: str, runs: Sequence[PreviewRun]) -> Table:
    """One line per preview of a store: electricity, range, comfort hours, verdict, seconds."""
    table = Table(title=f"Twin previews (simulated): {site}", title_justify="left")
    for name, justify in (
        ("Card or intervention", "left"),
        ("kWh", "right"),
        ("Range", "right"),
        ("Comfort h", "right"),
        ("Humid h", "right"),
        ("Guard", "left"),
        ("s", "right"),
    ):
        table.add_column(name, justify=justify)  # pyright: ignore[reportArgumentType]
    for r in runs:
        p = r.preview
        comfort: Mapping[str, Any] = p.get("comfort") or {}
        has = p.get("kwh") is not None
        table.add_row(
            str(p["target"]),
            f"{p['kwh']:,.0f}" if has else "",
            f"{p['kwh_low']:,.0f} to {p['kwh_high']:,.0f}" if has else "",
            f"{comfort['hours_out_before']} to {comfort['hours_out_after']}" if has else "",
            f"{comfort['humid_before']} to {comfort['humid_after']}" if "humid_before" in comfort else "",
            str(p["verdict"]).replace("_", " "),
            "cached" if r.cached else f"{r.seconds:.1f}",
        )
    return table


# --------------------------------------------------------------------------- the store


_WRITE = """
MATCH (t:{label} {{id: $target}})
CREATE (p:{preview})
SET p = $props
CREATE (p)-[:{rel}]->(t)
"""


def node_properties(preview: Mapping[str, Any], as_of: dt.date) -> dict[str, Any]:
    """The ``TwinPreview`` node of a preview: its figures, verdict and comfort totals, typed as
    ``graph_type.cypher`` declares them (the whole preview stays in the bundle's ``previews.json``)."""
    window: Mapping[str, Any] = preview.get("window") or {}
    comfort: Mapping[str, Any] = preview.get("comfort") or {}
    day = dt.date.fromisoformat
    props: dict[str, Any] = {
        "id": preview["id"],
        "target": preview["target"],
        "title": f"{LABEL.capitalize()}: {preview['title']}",
        "simulated": True,
        "method": preview["method"],
        "as_of": day(preview.get("as_of") or as_of.isoformat()),
        "window_start": day(window.get("start") or as_of.isoformat()),
        "window_end": day(window.get("end") or as_of.isoformat()),
        "remedy": preview["remedy"],
        "verdict": preview["verdict"],
        "reason": preview["reason"],
        "digest": preview["digest"],
        "in_force": list(preview.get("in_force") or []),
        "refused_zones": [str(r["zone"]) for r in preview.get("refused_rooms") or []],
    }
    for name in ("kwh", "kwh_low", "kwh_high", "kwh_th", "building_kwh"):
        if preview.get(name) is not None:
            props[name] = float(preview[name])
    for name, key in (
        ("comfort_hours_before", "hours_out_before"),
        ("comfort_hours_after", "hours_out_after"),
        ("humid_hours_before", "humid_before"),
        ("humid_hours_after", "humid_after"),
    ):
        if comfort.get(key) is not None:
            props[name] = int(comfort[key])
    return props


def write_previews(db: relate.Connection, previews: Sequence[Mapping[str, Any]], as_of: dt.date) -> int:
    """Write each preview as a ``TwinPreview`` node that ``PREVIEWS`` its card or intervention."""
    with transaction(db):
        for p in previews:
            query = _WRITE.format(label=p["target_label"], preview=Label.TWIN_PREVIEW, rel=Rel.PREVIEWS)
            db.execute(query, {"target": p["target"], "props": node_properties(p, as_of)})
    return len(previews)


def _write_store_previews(ctx: BuildContext, site: Site) -> dict[str, int]:
    db = open_store(ctx.work_dir)
    try:
        catalog = Catalog.load(ctx.root / "queries")
        previewer = StorePreviewer(site, ctx.work_dir, root=ctx.root, cache_dir=ctx.root / CACHE)
        plans = plan_targets(db, catalog, site)
        previews = [previewer.run(db, catalog, plan).preview for plan in plans]
        written = write_previews(db, previews, _horizon(db, catalog))
    finally:
        db.close()
    return {Label.TWIN_PREVIEW.value: written}


def write_campus_previews(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook, after the inbox: a twin preview of every open card and measured intervention."""
    return _write_store_previews(ctx, "campus")


def write_hotel_previews(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook, after the inbox: a twin preview of every open card."""
    return _write_store_previews(ctx, "hotel")
