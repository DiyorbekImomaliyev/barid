"""The campus scenario report: per planted fault, precision and recall, and every false alarm.

Everything numeric comes from :func:`barid.fdd.campus.summarise_campus`. The short readings
of the false alarms are printed only when the computed pattern they describe is present.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from barid.fdd.rules import rules_for

__all__ = ["campus_markdown", "write_campus_reports"]

_ZONE_RULES = ("zone_overcooled_unscheduled", "zone_too_cold")


def _num(value: float | None, digits: int = 2) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f} %" if whole else "n/a"


def _fault_rows(faults: Sequence[Mapping[str, Any]]) -> list[str]:
    rows = [
        "| Fault | Rule | Active entity-days | Alarmed | Missed | False alarms | Precision | Recall "
        "| Days to first alarm |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for fault in faults:
        scores = [*fault["rules"], fault["combined"]] if len(fault["rules"]) > 1 else fault["rules"]
        for score in scores:
            rule = "all of its rules" if score["rule"] == "any" else f"`{score['rule']}`"
            if not score["bound"]:
                rule += " (not bound)"
            first = score["days_to_first_alarm"]
            rows.append(
                f"| {fault['id']} | {rule} | {fault['active_entity_days']} | {score['tp']} | {score['fn']} "
                f"| {score['fp']} | {_num(score['precision'])} | {_num(score['recall'])} "
                f"| {'-' if first is None else first} |"
            )
    return rows


def _still_running(faults: Sequence[Mapping[str, Any]], end: str) -> list[str]:
    """The faults that run to the end of the data, and whether their rules still hold a case open.

    A case is open when its rule was still recurring within a week of the last sample, which is
    what puts a fault on the facility manager's list on the last day.
    """
    running = [f for f in faults if f["end"] >= end]
    if not running:
        return []
    rows = [
        "## Still running when the data ends",
        "",
        f"Faults planted to run to {end}. Each needs an open case on the last day: a rule that was "
        "still recurring within a week of the last sample.",
        "",
        "| Fault | Kind | Building | Started | Days to first alarm | Open cases on the last day |",
        "|---|---|---|---|---:|---|",
    ]
    for fault in running:
        first = fault["combined"]["days_to_first_alarm"]
        cases = (
            "; ".join(
                f"`{c['rule']}` on {c['equipment']} since {c['since'][:10]}" for c in fault["open_at_end"]
            )
            or "none"
        )
        rows.append(
            f"| {fault['id']} | {fault['kind']} | {fault['building']} | {fault['start']} "
            f"| {'-' if first is None else first} | {cases} |"
        )
    return [*rows, ""]


def _fault_notes(fault: Mapping[str, Any]) -> list[str]:
    lines = [
        f"**{fault['id']} {fault['title']}** ({fault['start']} to {fault['end']}, `{fault['kind']}`)",
        "",
    ]
    lines.append(f"- Judged on: {', '.join(fault['observed']) or 'nothing'}.")
    if fault["unobserved"]:
        lines.append(
            f"- Not judged: {', '.join(fault['unobserved'])}. None of this fault's rules binds to them "
            "(they have no points in the graph, or are a kind of entity those rules do not judge)."
        )
    missed = fault["missed_days"]
    if missed:
        shown = ", ".join(missed[:12]) + (f" and {len(missed) - 12} more" if len(missed) > 12 else "")
        lines.append(f"- Active days with no alarm: {shown}.")
    check = fault.get("evidence_check")
    if check:
        weekdays = ", ".join(f"{day} {n}" for day, n in check["by_weekday"].items())
        lines.append(
            f"- The twin's own evidence for this fault ({check['criterion']}) holds on "
            f"{check['entity_days']} of the {fault['active_entity_days']} active days ({weekdays}); "
            f"the rules alarmed on {check['alarmed']} of them. On the other days the weakened coil still "
            "met its setpoint, so there was nothing to detect."
        )
    lines.append("")
    return lines


def _false_alarm_table(summary: Mapping[str, Any]) -> list[str]:
    groups: Sequence[Mapping[str, Any]] = summary["false_alarms"]
    by_rule: dict[str, list[Mapping[str, Any]]] = {}
    for group in groups:
        by_rule.setdefault(group["rule"], []).append(group)
    rows = [
        "| Rule | False entity-days | Entities | In Dec-Feb | Most common weekday |",
        "|---|---:|---:|---:|---|",
    ]
    for rule, items in by_rule.items():
        days = sum(g["days"] for g in items)
        if not days:
            continue
        winter = sum(g["by_season"].get("DJF", 0) for g in items)
        weekdays: Counter[str] = Counter()
        for g in items:
            weekdays.update(g["by_weekday"])
        day, count = weekdays.most_common(1)[0]
        rows.append(
            f"| `{rule}` | {days} | {len(items)} | {_pct(winter, days)} | {day} ({_pct(count, days)}) |"
        )
    return rows if len(rows) > 2 else ["No false alarms."]


def _readings(summary: Mapping[str, Any]) -> list[str]:
    """Plain-language readings of the false-alarm patterns the numbers show."""
    groups: Sequence[Mapping[str, Any]] = summary["false_alarms"]
    out: list[str] = []
    zone = [g for g in groups if g["rule"] in _ZONE_RULES]
    zone_days = sum(g["days"] for g in zone)
    zone_winter = sum(g["by_season"].get("DJF", 0) for g in zone)
    if zone_days and zone_winter / zone_days >= 0.8:
        out.append(
            f"- **Zone rules in winter.** {_pct(zone_winter, zone_days)} of the {zone_days} false "
            "entity-days of the two zone rules fall in December to February. Both rules compare a "
            "zone with its 23.5 °C cooling setpoint from the graph; on mild winter days Doha zones sit "
            "below it while the AHU runs, which is a cool zone, not one the plant is overcooling (the "
            "campus has no heating). This includes the S1 zones after the fix that ended S1. The live "
            "zone setpoint, which the graph exposes as a `Zone_Air_Temperature_Setpoint` point, would "
            "separate the two: S1 held its zones at a 21 °C setpoint. That change has not been made, "
            "because it would be fitted to this result."
        )
    for row in summary.get("operating_schedules", []):
        removed = row["false_alarms_removed"]
        if row["rule"] == "ahu_cooling_ramadan_offhours" and set(removed["by_weekday"]) == {"Sat"}:
            entities = ", ".join(removed["entities"])
            out.append(
                f"- **Library Saturdays in Ramadan.** Without schedules the Ramadan rule raised "
                f"{removed['entity_days']} false entity-days, all Saturdays on {entities}: "
                "the library's weekend is Friday only, so a fixed calendar treats its Saturdays in Ramadan "
                "as working days with Ramadan hours. The library's schedule in the graph keeps Saturday "
                "hours, and a term Saturday resolves to the `saturday` day type before `ramadan`, so those "
                "days are no longer judged against Ramadan hours."
            )
    saturated = [g for g in groups if g["rule"] == "ahu_sat_high_cooling_saturated"]
    if saturated and all(set(g["by_weekday"]) <= {"Sat", "Sun"} for g in saturated):
        dates = sorted({g["first"] for g in saturated} | {g["last"] for g in saturated})
        out.append(
            f"- **Weekend pull-down.** The capacity rule's {sum(g['days'] for g in saturated)} false "
            f"entity-days ({', '.join(dates)}, on {', '.join(g['entity'] for g in saturated)}) are the "
            "first opening after a closed day in midsummer: a healthy coil, valve fully open, pulling "
            "down a heat-soaked building for longer than APAR's 90 min start-up delay."
        )
    return out


def _counts(counts: Mapping[str, int]) -> str:
    return f"{counts['tp']} / {counts['fp']} / {counts['fn']}"


def _schedules(summary: Mapping[str, Any]) -> list[str]:
    rows: Sequence[Mapping[str, Any]] = summary.get("operating_schedules", [])
    if not rows:
        return []
    lines = [
        "## Operating schedules from the graph",
        "",
        "The two calendar rules read each AHU's `OperatingSchedule` (`FOLLOWS_SCHEDULE`) from the graph, "
        "judging each date by the edge in force on it (its `from` and `until` dates, inclusive), "
        "and resolve every date to a day type (closed, saturday, ramadan, term or break) from the site's "
        "closure, term and Ramadan events, through the function the twin runs its own schedules with. "
        "*Without schedules* re-judges the same bindings with the schedule withheld, which is the fixed "
        "calendar the rules used before: the building's weekend days, the closures, and the Ramadan "
        "event's working hours. Counts are entity-days (true alarms / false alarms / missed).",
        "",
        "| Rule | Fault | AHUs on a schedule | Without schedules | With schedules | False alarms removed "
        "| False alarms added | Newly missed |",
        "|---|---|---:|---|---|---:|---:|---|",
    ]
    for row in rows:
        missed = ", ".join(row["newly_missed"]) or "none"
        lines.append(
            f"| `{row['rule']}` | {', '.join(row['faults']) or '-'} | {len(row['units_with_schedule'])} "
            f"| {_counts(row['without_schedules'])} | {_counts(row['with_schedules'])} "
            f"| {row['false_alarms_removed']['entity_days']} | {row['false_alarms_added']['entity_days']} "
            f"| {missed} |"
        )
    lines += [
        "",
        "Each fault note says which basis applied (the schedule's id and the dates its version is in "
        "force, or the fallback) and, for the "
        "Ramadan rule, how far the unit ran outside its schedule's Ramadan hours.",
        "",
    ]
    return lines


def _unbound(summary: Mapping[str, Any]) -> list[str]:
    reasons: Mapping[str, str] = summary.get("unbound_reasons", {})
    lines: list[str] = []
    for rule in rules_for(summary["unbound_rules"]):
        if rule.id in reasons:
            lines.append(f"- `{rule.id}`: {reasons[rule.id]}.")
            continue
        lines.append(
            f"- `{rule.id}` needs {', '.join(rule.required)} on the {rule.equipment}; no campus "
            f"{rule.equipment} has all of them."
        )
    return lines


def campus_markdown(summary: Mapping[str, Any]) -> str:
    """The Markdown report for one campus run."""
    data = summary["dataset"]
    faults: Sequence[Mapping[str, Any]] = summary["faults"]
    found = [f for f in faults if f["combined"]["tp"]]
    start, end = (p[:10] if p else "?" for p in data["period"])
    lines = [
        "# Fault-detection rules on the simulated Doha campus",
        "",
        f"Generated by `barid fdd campus` on the Barid campus twin (store `{data['store']}`, ground truth "
        f"from `{data['scenario_file']}`). **The campus and its faults are simulated**: four buildings on "
        f"a district-cooling loop, hourly streams from {start} to {end}, {len(faults)} planted faults. "
        "The rules and thresholds are the ones scored on the LBNL data (APAR, NISTIR 7365), fixed before "
        "this run; the rules bind through the campus graph and never read the planted faults.",
        "",
        f"**{len(found)} of {len(faults)} planted faults were detected.** The unit is an entity-day "
        "(one AHU, ETS or zone on one local day). A fault's precision is the share of its rules' alarms, "
        "anywhere on the campus over the whole period, that fall on the fault's active entity-days.",
        "",
        "## Per planted fault",
        "",
        *_fault_rows(faults),
        "",
        *_still_running(faults, end),
    ]
    for fault in faults:
        lines += _fault_notes(fault)
    lines += [
        "## False alarms",
        "",
        "Alarms on entity-days that no planted fault a rule is meant for covers, over the whole period.",
        "",
        *_false_alarm_table(summary),
        "",
        *_readings(summary),
        "",
        *_schedules(summary),
    ]
    unbound = _unbound(summary)
    if unbound:
        lines += ["## Rules that do not bind on the campus", "", *unbound, ""]
    protocol = summary["protocol"]
    lines += [
        "## Protocol",
        "",
        f"- Unit: {protocol['unit']}.",
        f"- A fault is active on {protocol['active']}.",
        f"- Alarm: {protocol['alarm']}.",
        f"- False alarm: {protocol['false_alarm']}.",
        "- Rules meant for each kind of fault: "
        + "; ".join(
            f"{kind}: {', '.join(f'`{r}`' for r in rules)}"
            for kind, rules in protocol["expected_rules"].items()
        )
        + ".",
        "- The schedule rules judge cooling, not fan operation: an off-hours sample counts only while "
        "the cooling valve is open.",
        "",
    ]
    return "\n".join(lines)


def write_campus_reports(
    summary: Mapping[str, Any], directory: Path, stem: str = "campus_scenarios"
) -> list[Path]:
    """Write ``<stem>.json`` and ``<stem>.md`` under ``directory``."""
    directory.mkdir(parents=True, exist_ok=True)
    paths = [directory / f"{stem}.json", directory / f"{stem}.md"]
    paths[0].write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    paths[1].write_text(campus_markdown(summary), encoding="utf-8")
    return paths
