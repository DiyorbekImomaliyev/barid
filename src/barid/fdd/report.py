"""Render an LBNL evaluation summary as JSON, Markdown and an SVG figure.

Everything is rendered from the JSON-ready summary (:func:`barid.fdd.evaluate.summarise`), so
every number in the Markdown and the figure is one that the JSON also records. The figure is
hand-written SVG because the project has no plotting dependency; it carries its own light
and dark palettes (a validated single-hue ordinal ramp) and a native tooltip on every cell,
and the Markdown holds the same matrix as a table for readers who cannot see it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from html import escape
from pathlib import Path
from typing import Any

from barid.fdd.evaluate import CLASSES, NO_FAULT, SEASONS
from barid.fdd.rules import REGISTRY

__all__ = ["confusion_svg", "markdown", "write_reports"]

Summary = Mapping[str, Any]

SCENARIO_LABELS = {
    "fault_free": "Fault-free",
    "sat_bias": "SAT sensor +4 °C",
    "valve_stuck": "Valve stuck 50 %",
    "valve_leak": "Valve leaking",
    "damper_stuck": "OA damper stuck 75 %",
}
CLASS_LABELS = {
    NO_FAULT: ("None", ""),
    "cooling_valve_stuck": ("Valve", "stuck"),
    "cooling_valve_leak": ("Valve", "leak"),
    "oa_damper": ("OA", "damper"),
    "temperature_sensor": ("Temp.", "sensor"),
    "cooling_capacity": ("Cooling", "capacity"),
}
VARIANT_LABELS = {"all_points": "All points", "basic_points": "Basic BAS points only"}
_HEAD = 'font-size="11" text-anchor="middle"'

# Single-hue ordinal ramps (blue 250-700 on light, 600-100 on dark), validated with the
# dataviz skill's validator: monotone lightness, visible step gaps, light end >= 2:1.
_LIGHT_BINS = ("#86b6ef", "#5598e7", "#2a78d6", "#1c5cab", "#0d366b")
_DARK_BINS = ("#184f95", "#3987e5", "#6da7ec", "#9ec5f4", "#cde2fb")
_LIGHT_TEXT = ("#0b0b0b", "#0b0b0b", "#ffffff", "#ffffff", "#ffffff")
_DARK_TEXT = ("#ffffff", "#0b0b0b", "#0b0b0b", "#0b0b0b", "#0b0b0b")


def _pct(value: float | None, digits: int = 1) -> str:
    return "n/a" if value is None else f"{100 * value:.{digits}f} %"


def _num(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def _bin(share: float) -> int:
    """0 for an empty cell, else 1-5 by quintile of the row share."""
    return 0 if share <= 0 else min(5, int((share - 1e-9) * 5) + 1)


def _row_label(key: str, summary: Summary) -> str:
    return SCENARIO_LABELS.get(key, str(summary.get("title", key)))


def _style() -> str:
    def bins(fills: Sequence[str], texts: Sequence[str]) -> str:
        return "".join(
            f".b{i} rect{{fill:{fill}}}.b{i} text{{fill:{text}}}"
            for i, (fill, text) in enumerate(zip(fills, texts, strict=True), start=1)
        )

    light = (
        ".bg{fill:#fcfcfb}.ink{fill:#0b0b0b}.ink2{fill:#52514e}.muted{fill:#898781}"
        ".b0 rect{fill:#f0efec}.ring{fill:none;stroke:#0b0b0b;stroke-width:2}"
        + bins(_LIGHT_BINS, _LIGHT_TEXT)
    )
    dark = (
        ".bg{fill:#1a1a19}.ink{fill:#f0efec}.ink2{fill:#c3c2b7}.muted{fill:#898781}"
        ".b0 rect{fill:#2c2c2a}.ring{fill:none;stroke:#f0efec;stroke-width:2}" + bins(_DARK_BINS, _DARK_TEXT)
    )
    return (
        f"text{{font-family:system-ui,-apple-system,'Segoe UI',sans-serif}}{light}"
        f"@media (prefers-color-scheme: dark){{{dark}}}"
    )


def confusion_svg(summary: Summary) -> str:
    """Small multiples of the day-level confusion matrix, one panel per graph variant."""
    variants: Mapping[str, Any] = summary["variants"]
    keys = list(next(iter(variants.values()))["scenarios"])
    cell_w, cell_h, gap = 58, 34, 2
    left, top, panel_gap = 156, 112, 28
    panel_w = cell_w * len(CLASSES)
    width = left + len(variants) * panel_w + (len(variants) - 1) * panel_gap + 20
    height = top + cell_h * len(keys) + 78
    days = next(iter(variants.values()))["scenarios"][keys[0]]["operating_days"]
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
        f'height="{height}" role="img" aria-labelledby="title desc">',
        '<title id="title">Diagnosis by operating day on the LBNL single-duct AHU (simulated)</title>',
        '<desc id="desc">Two confusion matrices, all points and basic BAS points only. Rows are the '
        "scenario files, columns the class the rules diagnosed; each cell is the share of that file's "
        "operating days. The outlined cell in each row is the correct diagnosis. The same numbers are "
        "tabulated in lbnl_eval.md.</desc>",
        f"<style>{_style()}</style>",
        f'<rect class="bg" width="{width}" height="{height}" rx="8"/>',
        '<text class="ink" x="20" y="30" font-size="16" font-weight="600">'
        "Which fault the rules named, day by day</text>",
        f'<text class="ink2" x="20" y="50" font-size="12">LBNL single-duct AHU, simulated; {days} operating '
        "days per file; share of days per row; outlined cell = correct diagnosis</text>",
    ]
    for p, (variant, data) in enumerate(variants.items()):
        x0 = left + p * (panel_w + panel_gap)
        bound = len(data["bound_rules"])
        out.append(
            f'<text class="ink" x="{x0}" y="78" font-size="13" font-weight="600">'
            f"{escape(VARIANT_LABELS.get(variant, variant))}</text>"
            f'<text class="muted" x="{x0 + panel_w}" y="78" font-size="11" text-anchor="end">'
            f"{bound} rules bound</text>"
        )
        for c, name in enumerate(CLASSES):
            first, second = CLASS_LABELS.get(name, (name, ""))
            cx = x0 + c * cell_w + cell_w / 2
            out.append(
                f'<text class="ink2" x="{cx}" y="{top - 18}" {_HEAD}>{first}</text>'
                f'<text class="ink2" x="{cx}" y="{top - 5}" {_HEAD}>{second}</text>'
            )
        for r, key in enumerate(keys):
            scenario = data["scenarios"][key]
            total = scenario["operating_days"] or 1
            y = top + r * cell_h
            if p == 0:
                out.append(
                    f'<text class="ink" x="{left - 10}" y="{y + cell_h / 2 + 4}" font-size="12" '
                    f'text-anchor="end">{escape(_row_label(key, scenario))}</text>'
                )
            for c, name in enumerate(CLASSES):
                count = scenario["confusion"].get(name, 0)
                share = count / total
                x = x0 + c * cell_w
                tip = (
                    f"{_row_label(key, scenario)} diagnosed as {' '.join(CLASS_LABELS[name]).strip()}: "
                    f"{count} of {total} days ({_pct(share, 0)})"
                )
                label = (
                    f'<text x="{x + cell_w / 2}" y="{y + cell_h / 2 + 4}" font-size="12" '
                    f'text-anchor="middle">{round(100 * share)}</text>'
                    if count
                    else ""
                )
                out.append(
                    f'<g class="b{_bin(share)}"><title>{escape(tip)}</title>'
                    f'<rect x="{x + gap / 2}" y="{y + gap / 2}" width="{cell_w - gap}" '
                    f'height="{cell_h - gap}" rx="2"/>{label}</g>'
                )
                if name == scenario["truth"]:
                    out.append(
                        f'<rect class="ring" x="{x + 2}" y="{y + 2}" width="{cell_w - 4}" '
                        f'height="{cell_h - 4}" rx="2"/>'
                    )
    ly = top + cell_h * len(keys) + 30
    out.append(
        f'<text class="ink2" x="{left}" y="{ly + 12}" font-size="11" text-anchor="end">% of days</text>'
    )
    legend = ["0", "1-20", "21-40", "41-60", "61-80", "81-100"]
    for i, text in enumerate(legend):
        lx = left + 10 + i * 64
        out.append(
            f'<g class="b{i}"><rect x="{lx}" y="{ly}" width="18" height="16" rx="2"/></g>'
            f'<text class="ink2" x="{lx + 24}" y="{ly + 12}" font-size="11">{text}</text>'
        )
    rx = left + 10 + len(legend) * 64 + 12
    out.append(
        f'<g class="b0"><rect x="{rx}" y="{ly}" width="18" height="16" rx="2"/></g>'
        f'<rect class="ring" x="{rx + 1}" y="{ly + 1}" width="16" height="14" rx="2"/>'
        f'<text class="ink2" x="{rx + 24}" y="{ly + 12}" font-size="11">correct diagnosis</text>'
        f'<text class="muted" x="20" y="{height - 14}" font-size="10">Source: LBNL FDD Data Sets, '
        "single-duct AHU, DOI 10.25984/1881324, CC BY 4.0. Generated by barid fdd evaluate.</text>",
    )
    out.append("</svg>")
    return "\n".join(out) + "\n"


def _table(header: Sequence[str], rows: Sequence[Sequence[object]], align: str = "") -> list[str]:
    spec = align or "|".join(["---"] + ["---:"] * (len(header) - 1))
    lines = ["| " + " | ".join(header) + " |", f"|{spec}|"]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return lines


def _class_label(name: str) -> str:
    return " ".join(CLASS_LABELS.get(name, (name, ""))).strip()


def _confusion_rows(variant: Mapping[str, Any]) -> list[list[object]]:
    rows: list[list[object]] = []
    for key, scenario in variant["scenarios"].items():
        cells = [
            f"**{scenario['confusion'][name]}**" if name == scenario["truth"] else scenario["confusion"][name]
            for name in CLASSES
        ]
        rows.append([_row_label(key, scenario), scenario["operating_days"], *cells])
    return rows


def markdown(summary: Summary) -> str:
    """The human-readable report: headline, protocol, metrics, latency, confusion, checks."""
    variants: Mapping[str, Any] = summary["variants"]
    full, basic = variants["all_points"], variants.get("basic_points")
    scenarios: Mapping[str, Any] = full["scenarios"]
    checks: Mapping[str, Any] = summary["data_checks"]
    protocol: Mapping[str, Any] = summary["protocol"]
    baseline = next(s for s in scenarios.values() if s["truth"] == NO_FAULT)
    apar = summary["config"]["apar"]
    lines = [
        "# Fault-detection rules on the LBNL single-duct AHU",
        "",
        "Generated by `barid fdd evaluate` from the LBNL FDD Data Sets, single-duct AHU "
        f"(DOI {summary['dataset']['doi']}, CC BY 4.0). **The data are simulated** (one EnergyPlus AHU "
        "serving five zones of the DOE large-office reference building, Chicago weather, one-minute "
        "samples, each fault present all year).",
        "",
        f"The rules ran with the published APAR thresholds (NISTIR 7365 Table 4.1: temperature tolerance "
        f"{apar['eps_t']} °C, valve and damper tolerance {apar['eps_cc']}, outdoor-air fraction tolerance "
        f"{apar['eps_f']}, {apar['occupancy_delay_min']} min start-up and "
        f"{apar['mode_switch_delay_min']} min "
        f"mode-switch delays, {apar['persistence_min']} min persistence), fixed before any score was "
        "computed. Nothing was fitted to these files.",
        "",
        f"**False alarms: {baseline['alarm_days']} of {baseline['operating_days']} fault-free operating days "
        f"({_pct(full['false_alarm_rate'])}).**",
        "",
        "![Confusion matrices](lbnl_eval.svg)",
        "",
        "## Per fault class",
        "",
        "Precision, recall and F1 over the operating days of all five files, one class against the rest. "
        "*Basic points* re-runs the same rules on a graph holding only the points the dataset inventory "
        "lists as basic (what a typical building automation system exposes): the actuator-feedback rules "
        "then find no position sensors to bind to, and drop out without any change to a rule.",
        "",
    ]
    header = ["Fault class", "Days", "Precision", "Recall", "F1"]
    if basic:
        header += ["Precision (basic)", "Recall (basic)", "F1 (basic)"]
    rows: list[list[object]] = []
    for name, metric in full["classes"].items():
        row: list[object] = [
            _class_label(name),
            metric["support_days"],
            _num(metric["precision"]),
            _num(metric["recall"]),
            _num(metric["f1"]),
        ]
        if basic:
            other = basic["classes"][name]
            row += [_num(other["precision"]), _num(other["recall"]), _num(other["f1"])]
        rows.append(row)
    lines += _table(header, rows)
    lines += [
        "",
        "## Detection and latency",
        "",
        "Latency is counted in operating hours from the first operating minute of the year to the first "
        "correctly diagnosed alarm, and within each correctly diagnosed day from fan start to the alarm. "
        "APAR rules wait out the start-up delay and then the persistence, so they alarm about "
        f"{apar['occupancy_delay_min'] + apar['persistence_min']} min after fan start at the earliest; "
        f"feedback rules need only the persistence (about {apar['persistence_min']} min).",
        "",
    ]
    rows = []
    for key, scenario in scenarios.items():
        latency = scenario.get("latency") or {}
        within = latency.get("within_day_min") or {}
        rows.append(
            [
                _row_label(key, scenario),
                scenario["operating_days"],
                f"{scenario['alarm_days']} ({_pct(scenario['alarm_rate'], 0)})",
                f"{scenario['correct_days']} ({_pct(scenario['correct_rate'], 0)})",
                latency.get("operating_hours_to_first", "-") if latency else "-",
                within.get("median", "-") if latency else "-",
                within.get("p90", "-") if latency else "-",
            ]
        )
    lines += _table(
        ["File", "Days", "Alarm days", "Correct days", "Hours to first", "Median min", "p90 min"], rows
    )
    lines += ["", "## Confusion matrix (days)", ""]
    for name, variant in variants.items():
        lines += [f"**{VARIANT_LABELS.get(name, name)}**", ""]
        lines += _table(["File", "Days", *(_class_label(c) for c in CLASSES)], _confusion_rows(variant))
        lines.append("")
    lines += [
        "## By season (all points)",
        "",
        "Share of each file's operating days diagnosed correctly (fault-free: days with no alarm).",
        "",
    ]
    rows = [
        [_row_label(key, s), *(_pct(s["correct_rate_by_season"].get(season), 0) for season in SEASONS)]
        for key, s in scenarios.items()
    ]
    lines += _table(["File", *SEASONS], rows)
    lines += ["", *_climate_paragraph(scenarios)]
    lines += ["", "## Alarm days by rule (all points)", ""]
    rule_ids = list(baseline["rule_alarm_days"])
    rows = [
        [f"`{rule}`", *(s["rule_alarm_days"].get(rule, 0) for s in scenarios.values())] for rule in rule_ids
    ]
    lines += _table(["Rule", *(_row_label(k, s) for k, s in scenarios.items())], rows)
    lines += ["", *_unscored_paragraph(protocol, scenarios, checks)]
    lines += ["", "## Rules that do not apply to this dataset", ""]
    lines += _unbound_lines(baseline["unbound_rules"])
    lines += ["", "## Protocol", ""]
    lines += [f"- Unit: {protocol['unit']}."]
    lines += [
        "- Diagnosis on a day with alarms: the most specific rule wins, in the order "
        + ", ".join(f"`{d}`" for d in protocol["diagnosis_priority"])
        + "."
    ]
    lines += [f"- {note}" for note in protocol["notes"]]
    lines += [f"- Excluded `{key}`: {reason}" for key, reason in protocol["excluded"].items()]
    lines += ["", "## Data checks", "", "Measured from the files by the same command:", ""]
    lines += _check_lines(checks)
    return "\n".join(lines) + "\n"


def _climate_paragraph(scenarios: Mapping[str, Any]) -> list[str]:
    sat, leak = scenarios.get("sat_bias"), scenarios.get("valve_leak")
    if not sat or not leak:
        return []
    return [
        f"The supply-air sensor bias and the valve leak are found on {_pct(sat['correct_rate'], 0)} and "
        f"{_pct(leak['correct_rate'], 0)} of days over the year but on "
        f"{_pct(sat['correct_rate_by_season']['JJA'], 0)} "
        f"and {_pct(leak['correct_rate_by_season']['JJA'], 0)} of summer (June-August) days. Both are only "
        "observable when the cooling coil is commanded shut (free cooling for the sensor rule, a closed "
        "valve for the leak rules), and in summer the coil is almost never shut. A building in a "
        "cooling-dominated climate such as Doha's runs like this Chicago summer for most of the year, so "
        "there these two faults need other evidence "
        "(a model-based expectation of supply-air temperature, or chilled-water energy at the ETS).",
    ]


def _unscored_paragraph(
    protocol: Mapping[str, Any], scenarios: Mapping[str, Any], checks: Mapping[str, Any]
) -> list[str]:
    unscored: Sequence[str] = protocol.get("unscored_rules", [])
    if "zone_too_cold" not in unscored:
        return []
    days = {key: s["rule_alarm_days"].get("zone_too_cold", 0) for key, s in scenarios.items()}
    baseline = next(key for key, s in scenarios.items() if s["truth"] == NO_FAULT)
    medians = checks.get("baseline_zone_temp_median_while_operating_c", {})
    shares = checks.get("baseline_share_of_operating_minutes_below_heating_setpoint_minus_eps_t", {})
    low, high = min(medians.values(), default=0.0), max(medians.values(), default=0.0)
    return [
        "`zone_too_cold` is not scored (the dataset labels AHU faults only). "
        f"It alarms on {days[baseline]} of "
        f"{scenarios[baseline]['operating_days']} fault-free days because the simulated zones run cold "
        f"against the documented 21.1 °C heating setpoint: the median zone temperature while the fan runs "
        f"is {low:.1f}-{high:.1f} °C, and {_pct(max(shares.values(), default=0.0), 0)} "
        "of operating minutes in the "
        "coldest zone are more than 2 °C below it. That is a property of the simulation, reported rather "
        "than tuned away.",
    ]


def _unbound_lines(unbound: Sequence[str]) -> list[str]:
    rules = {rule.id: rule for rule in REGISTRY}
    lines: list[str] = []
    for rule_id in unbound:
        rule = rules.get(rule_id)
        if rule is None:
            continue
        context = (
            " plus the rooms, timetable or site calendar it joins against"
            if rule.code.startswith("CTX-")
            else ""
        )
        lines.append(
            f"- `{rule_id}` needs {', '.join(rule.required)} on the {rule.equipment}{context}; "
            "the LBNL graph has none, so its binding query returns nothing."
        )
    return lines


def _check_lines(checks: Mapping[str, Any]) -> list[str]:
    text = {
        "first_timestamp": "First timestamp",
        "occupancy_signal_equals_fan_status": "Occupancy signal SYS_CTL equals the supply-fan status "
        "on every row",
        "supply_fan_speed_distinct_values": "Distinct values of SF_SPD (a constant, so marked unreliable)",
        "mean_operating_hours_by_labelled_weekday": "Mean operating hours by labelled weekday (the "
        "simulation calendar runs one day behind the labels)",
        "baseline_zone_temp_median_while_operating_c": "Median baseline zone temperature while "
        "operating (°C)",
        "baseline_share_of_operating_minutes_below_heating_setpoint_minus_eps_t": "Share of baseline "
        "operating minutes more than 2 °C below the heating setpoint",
        "valve_leak_position_when_commanded_closed": "Leak file: median valve position when commanded "
        "closed (all severities are this one file)",
        "valve_stuck_position_median": "Stuck-valve file: median valve position while operating",
        "damper_stuck_position_median": "Stuck-damper file: median damper position while operating",
        "oa_bias_max_abs_difference_from_baseline_c": "oa_bias file: largest outdoor-air temperature "
        "difference from the baseline (°C), far below the nominal bias",
    }
    lines: list[str] = []
    for key, value in checks.items():
        shown = (
            ", ".join(f"{k} {v}" for k, v in value.items())
            if isinstance(value, Mapping)
            else ", ".join(str(v) for v in value)
            if isinstance(value, list)
            else str(value)
        )
        lines.append(f"- {text.get(key, key)}: {shown}")
    return lines


def write_reports(summary: Summary, directory: Path, *, stem: str = "lbnl_eval") -> list[Path]:
    """Write ``<stem>.json``, ``<stem>.md`` and ``<stem>.svg`` into ``directory``."""
    directory.mkdir(parents=True, exist_ok=True)
    paths = [directory / f"{stem}.{suffix}" for suffix in ("json", "md", "svg")]
    paths[0].write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    paths[1].write_text(markdown(summary), encoding="utf-8")
    paths[2].write_text(confusion_svg(summary), encoding="utf-8")
    return paths
