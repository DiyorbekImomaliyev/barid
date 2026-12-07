"""``reports/whatif/whatif``: the twin preview of every open card, and I1 and I2 against M&V.

Two tables. The first is the preview the build writes for each open card on both sites: the
electricity over the window with its weather range, the comfort hours before and after, and the
guard's verdict. The second sets each measured intervention's preview, made as on the day before
it was applied, against what M&V then measured on the same meter, and splits the gap: the twin
on the window's own weather (known only afterwards) shows how much is the year's weather and how
much is between the twin and the M&V estimate.

Seconds to compute are not part of the report (they vary run to run); ``barid whatif`` prints them.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from barid.catalog import Catalog
from barid.live.whatif import LABEL, METHOD, STORES, Site, StorePreviewer, plan_targets
from barid.paths import write_report
from barid.store import open_store

__all__ = ["REPORT", "build_report", "report_markdown", "write_whatif_report"]

REPORT = Path("reports") / "whatif" / "whatif.json"


def _card_row(preview: Mapping[str, Any]) -> dict[str, Any]:
    comfort: Mapping[str, Any] = preview.get("comfort") or {}
    return {
        "target": preview["target"],
        "remedy": preview["remedy"],
        "verdict": preview["verdict"],
        "kwh": preview.get("kwh"),
        "kwh_low": preview.get("kwh_low"),
        "kwh_high": preview.get("kwh_high"),
        "comfort_hours_before": comfort.get("hours_out_before"),
        "comfort_hours_after": comfort.get("hours_out_after"),
        "humid_hours_before": comfort.get("humid_before"),
        "humid_hours_after": comfort.get("humid_after"),
        "refused_zones": [r["zone"] for r in preview.get("refused_rooms") or []],
        "reason": preview["reason"],
    }


def _versus(preview: Mapping[str, Any], hindsight: Mapping[str, Any]) -> dict[str, Any]:
    measured: Mapping[str, Any] = preview["measured"]
    meter = [w["meter_kwh_th"] for w in preview["by_weather"]]
    central = meter[0]
    own = hindsight["by_weather"][0]["meter_kwh_th"]
    saved, low, high = float(measured["saved_kwh"]), float(measured["ci_low"]), float(measured["ci_high"])
    return {
        "site": preview["site"],
        "meter": measured["meter"],
        "window": preview["window"],
        "as_of": preview["as_of"],
        "preview_kwh_th": central,
        "preview_low_kwh_th": min(meter),
        "preview_high_kwh_th": max(meter),
        "preview_weather": preview["weather"]["range"],
        "own_weather_kwh_th": own,
        "measured_kwh_th": saved,
        "measured_interval_kwh_th": [low, high],
        "measured_confidence": measured.get("confidence"),
        "gap_kwh_th": round(central - saved, 1),
        "gap_pct": round(100.0 * (central - saved) / saved, 1),
        "weather_part_kwh_th": round(central - own, 1),
        "twin_vs_mv_kwh_th": round(own - saved, 1),
        "preview_inside_interval": low <= central <= high,
        "preview_kwh": preview["kwh"],
        "measured_kwh": measured.get("saved_kwh_elec"),
    }


def build_report(root: Path, *, cache_dir: Path | None = None) -> dict[str, Any]:
    """Every open card's preview on both sites, and each measured intervention against M&V."""
    sites: dict[str, list[dict[str, Any]]] = {}
    versus: dict[str, dict[str, Any]] = {}
    unmodelled: dict[str, dict[str, Any]] = {}
    catalog = Catalog.load(root / "queries")
    for site in STORES:
        site_: Site = site
        previewer = StorePreviewer(site_, root / "stores" / STORES[site_], root=root, cache_dir=cache_dir)
        db = open_store(previewer.store, read_only=True)
        try:
            rows: list[dict[str, Any]] = []
            for plan in plan_targets(db, catalog, site_):
                preview = previewer.run(db, catalog, plan).preview
                if plan.measured is None or plan.fix is None:
                    rows.append(_card_row(preview))
                    continue
                if "by_weather" not in preview:  # an intervention the twin cannot step yet
                    unmodelled[plan.target] = {
                        "site": site,
                        "verdict": preview["verdict"],
                        "reason": preview["reason"],
                    }
                    continue
                known = dataclasses.replace(plan.fix, as_of=plan.fix.window[1])
                hindsight = previewer.run(db, catalog, dataclasses.replace(plan, fix=known)).preview
                versus[plan.target] = _versus(preview, hindsight)
            sites[site] = rows
        finally:
            db.close()
    return {
        "title": "Twin previews of the open cards, and the measured interventions against M&V",
        "kind": LABEL,
        "simulated": True,
        "method": METHOD,
        "sites": sites,
        "interventions": versus,
        "not_modelled": unmodelled,
    }


def _n(value: float | None) -> str:
    return "" if value is None else f"{value:,.0f}"


def report_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        "# Twin previews",
        "",
        "What the twin says each open card's fix would do over the 365 days to the store's last day,",
        "before anyone decides. A twin preview is a simulation, not a measured saving: kWh is electricity",
        "(chilled water at 0.9 kW/TR plus the buildings' own meters). Each day takes its own weather if",
        "the store had seen it, else the same day a year earlier; the range is the same pair run with each",
        "month's mildest and hottest year on record by then. Comfort is occupied hours outside the band",
        "(1 K below, 2 K above the set point), and, in hotel guest rooms, hours above the 60 % RH cap.",
        "The guard refuses a fix that leaves a zone out of band for more than 3 % of its occupied hours",
        "with more than 1 % added. Seconds to compute are printed by `barid whatif`, not stored here.",
        "",
    ]
    for site, rows in report["sites"].items():
        lines += [
            f"## {site.capitalize()}",
            "",
            "| Card | Fix | kWh | Range | Comfort h before / after | Humid h before / after | Verdict |",
            "|---|---|--:|--:|--:|--:|---|",
        ]
        for r in rows:
            comfort = (
                f"{r['comfort_hours_before']} / {r['comfort_hours_after']}"
                if r["comfort_hours_before"] is not None
                else ""
            )
            humid = (
                f"{r['humid_hours_before']} / {r['humid_hours_after']}"
                if r["humid_hours_before"] is not None
                else ""
            )
            span = f"{_n(r['kwh_low'])} to {_n(r['kwh_high'])}" if r["kwh"] is not None else ""
            lines.append(
                f"| `{r['target']}` | {r['remedy']} | {_n(r['kwh'])} | {span} | {comfort} | {humid} | "
                f"{r['verdict'].replace('_', ' ')} |"
            )
        lines.append("")
    lines += [
        "## The twin's interventions against M&V",
        "",
        "Each preview is made as on the day before the intervention: the weather after that day is",
        "not known, so each day takes the same day a year earlier. It is set against what M&V measured",
        "on the same meter over the same reporting window. The twin on the window's own weather, known",
        "only afterwards, splits the gap into the year's weather and the twin against the M&V estimate.",
        "M&V's interval is the calibrated one where the store holds it (`mv_outcomes`).",
        "",
        "| Intervention | Site | Meter | Preview kWh_th | Own weather kWh_th "
        "| Measured kWh_th (interval) | Gap |",
        "|---|---|---|--:|--:|--:|--:|",
    ]
    for name, v in report["interventions"].items():
        low, high = v["measured_interval_kwh_th"]
        level = f"{100 * v['measured_confidence']:.0f} %: " if v.get("measured_confidence") else ""
        lines.append(
            f"| {name} | {v['site']} | {v['meter']} | {_n(v['preview_kwh_th'])} | "
            f"{_n(v['own_weather_kwh_th'])} | {_n(v['measured_kwh_th'])} ({level}{_n(low)} to {_n(high)}) | "
            f"{v['gap_kwh_th']:+,.0f} ({v['gap_pct']:+.1f} %) |"
        )
    lines.append("")
    for name, v in report["interventions"].items():
        inside = "inside" if v["preview_inside_interval"] else "outside"
        low, high = v["measured_interval_kwh_th"]
        own = "inside" if low <= v["own_weather_kwh_th"] <= high else "outside"
        lines.append(
            f"- **{name}**: the preview is {v['gap_pct']:+.1f} % from the measurement, "
            f"{inside} M&V's interval; "
            f"{v['weather_part_kwh_th']:+,.0f} kWh_th of the gap is the year's weather, "
            f"{v['twin_vs_mv_kwh_th']:+,.0f} kWh_th is between the twin and the M&V estimate "
            f"(the twin on the year's own weather lies {own} the interval)."
        )
    for name, u in report["not_modelled"].items():
        lines.append(f"- **{name}** ({u['site']}): no preview. {u['reason']}")
    measured = {v["site"] for v in report["interventions"].values()} | {
        u["site"] for u in report["not_modelled"].values()
    }
    lines.append("")
    for site in report["sites"]:
        if site not in measured:
            lines += [f"The {site} holds no measured intervention, so it has no row here.", ""]
    return "\n".join(lines)


def write_whatif_report(root: Path, *, cache_dir: Path | None = None) -> dict[str, Any]:
    """Write ``reports/whatif/whatif.json`` and its Markdown summary."""
    report = build_report(root, cache_dir=cache_dir)
    write_report(report, root / REPORT, report_markdown(report))
    return report
