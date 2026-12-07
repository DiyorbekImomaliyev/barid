"""Score a plain same-weekday z-score comparator beside the unexplained-energy detector.

Both are judged on the same simulated meter-days (the days the detector judged), by one scoring
function (``barid.stats.comparator.score_block``). The comparator's threshold is chosen on the
development period, the judged days before ``TEST_FROM``, and never sees the test days. The
detector is run as shipped (``barid.mv.anomaly`` is read, not changed); its counts must equal the
committed ``reports/mv/anomaly_detection.json`` or this script stops.

Writes ``reports/ml/anomaly_comparator.json`` and ``.md``. This is the one place that joins
``barid.stats`` (the comparator) to ``barid.mv`` (the detector), because ``stats`` sits below ``mv``.

Usage: uv run python scripts/compare_unexplained_energy.py [--check]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from barid.mv.anomaly import TEST_FROM, DetectorConfig, MeterScoring, detect, planted_faults
from barid.mv.campus import read_series
from barid.paths import repo_root
from barid.stats import comparator as cmp
from barid.stats.comparator import ComparatorConfig, Fault

COMMAND = "uv run python scripts/compare_unexplained_energy.py"
OUT = Path("reports") / "ml" / "anomaly_comparator"
DETECTOR = "unexplained-energy detector"
COMPARATOR = cmp.COMPARATOR_NAME
TZ = "Asia/Qatar"


def _inputs(root: Path) -> tuple[pd.DataFrame, dict[str, Any], dict[str, tuple[str, bool]], list[Fault]]:
    store = root / "stores" / "timeseries" / "qa-doh-campus"
    series = read_series(store / "meters.parquet", store / "weather.parquet")
    scenario: dict[str, Any] = yaml.safe_load(
        (root / "src/barid/twin/scenarios/doha_campus.yaml").read_text(encoding="utf-8")
    )
    streams = pd.read_csv(store / "streams.csv")
    meters_table = streams[
        streams["kind"].isin(["chilledwater", "electricity"]) & streams["brick_class"].str.endswith("Meter")
    ]
    meters = {str(r.stream_id): (str(r.kind), True) for r in meters_table.itertuples()}
    buildings: dict[str, list[str]] = {}
    for r in meters_table.itertuples():
        buildings.setdefault(str(r.building), []).append(str(r.stream_id))
    truth = json.loads((root / "reports/twin/campus_ground_truth.json").read_text(encoding="utf-8"))
    faults = [Fault(f.id, f.start, f.end, f.meters) for f in planted_faults(truth, buildings)]
    return series, scenario, meters, faults


def _frame(scorings: list[MeterScoring], series: pd.DataFrame, config: ComparatorConfig) -> pd.DataFrame:
    """One row per judged meter-day: the detector's verdict and the comparator's score."""
    parts: list[pd.DataFrame] = []
    for s in scorings:
        daily = cmp.daily_energy(series[s.meter].dropna(), TZ)
        z = cmp.same_weekday_z(daily, config)
        by_day = {ts.date(): (float(daily.loc[ts]), float(z.loc[ts])) for ts in daily.index}
        parts.append(
            pd.DataFrame(
                {
                    "meter": s.meter,
                    "day": [d.day for d in s.days],
                    "raised_detector": [d.verdict.raised for d in s.days],
                    "actual": [d.actual for d in s.days],
                    "energy": [by_day.get(d.day, (float("nan"), float("nan")))[0] for d in s.days],
                    "z": [by_day.get(d.day, (float("nan"), float("nan")))[1] for d in s.days],
                }
            )
        )
    return pd.concat(parts, ignore_index=True)


def _extra(  # noqa: PLR0917
    scorings: list[MeterScoring],
    series: pd.DataFrame,
    faults: list[Fault],
    threshold: float,
    config: ComparatorConfig,
    detector_config: DetectorConfig,
) -> list[dict[str, Any]]:
    """Faults on meters the detector did not judge (its baseline missed Guideline 14 on its own fit)."""
    rows: list[dict[str, Any]] = []
    for s in (x for x in scorings if not x.judged):
        daily = cmp.daily_energy(series[s.meter].dropna(), TZ)
        z = cmp.same_weekday_z(daily, config)
        first = daily.index.min() + pd.Timedelta(days=detector_config.scoring_start)
        for f in faults:
            if s.meter not in f.meters or f.start < TEST_FROM:
                continue
            window = z[
                (z.index >= max(first, pd.Timestamp(f.start))) & (z.index <= pd.Timestamp(f.end))
            ].dropna()
            hits = window[window > threshold]
            rows.append(
                {
                    "fault": f.id,
                    "meter": s.meter,
                    "scored_days": len(window),
                    "raised_days": len(hits),
                    "detected": bool(len(hits)),
                    "delay_days": None if hits.empty else (hits.index[0].date() - f.start).days,
                }
            )
    return rows


def _rows(summary: dict[str, Any], development: dict[str, Any]) -> list[dict[str, Any]]:
    """Flat rows in percent, one per detector, for the model card to read figures from."""

    def pct(v: float) -> float:
        return round(100.0 * v, 1)

    out: list[dict[str, Any]] = []
    for label, name in (("detector", DETECTOR), ("comparator", COMPARATOR)):
        d, dev = summary["detectors"][name], development["detectors"][name]
        out.append(
            {
                "which": label,
                "faults": d["faults"],
                "detected": d["detected"],
                "detection_low_pct": pct(d["detection_interval"][0]),
                "detection_high_pct": pct(d["detection_interval"][1]),
                "median_delay_days": d["median_delay_days"],
                "raised_days": d["raised_days"],
                "judged_days": d["judged_days"],
                "false_alarm_pct": pct(d["false_alarm_rate"]),
                "false_alarm_low_pct": pct(d["false_alarm_interval"][0]),
                "false_alarm_high_pct": pct(d["false_alarm_interval"][1]),
                "development_false_alarm_pct": pct(dev["false_alarm_rate"]),
            }
        )
    diff = summary["false_alarm_difference"]
    out.append(
        {
            "which": "difference",
            "false_alarm_pct": pct(diff["value"]),
            "false_alarm_low_pct": pct(diff["interval"][0]),
            "false_alarm_high_pct": pct(diff["interval"][1]),
            "meter_months": summary["meter_months"],
        }
    )
    return out


def build(root: Path) -> dict[str, Any]:
    series, scenario, meters, faults = _inputs(root)
    detector_config = DetectorConfig()
    scorings = detect(
        series,
        meters,
        scenario=scenario,
        station=str(scenario["weather_station"]["id"]),
        config=detector_config,
    )
    config = ComparatorConfig()
    frame = _frame(scorings, series, config)
    fit_end = {s.meter: s.fit_end for s in scorings}
    start = {s.meter: s.scoring_start for s in scorings}
    last = max(frame["day"])
    dev_last = TEST_FROM - dt.timedelta(days=1)
    dev = frame[frame["day"] <= dev_last]
    chosen = cmp.choose_threshold(
        dev[["meter", "day", "z"]].fillna(float("-inf")),
        faults,
        fit_end=fit_end,
        scoring_start=start,
        first=min(frame["day"]),
        last=dev_last,
        target=config.target_false_alarm,
    )
    threshold = float(chosen["threshold"])
    frame = frame.assign(raised_comparator=(frame["z"] > threshold).to_numpy())
    dev = frame[frame["day"] <= dev_last]
    test = frame[frame["day"] >= TEST_FROM]
    common = {"fit_end": fit_end, "scoring_start": start, "first": TEST_FROM, "last": last}
    scored = {
        DETECTOR: cmp.score_block(test, faults, column="raised_detector", **common),
        COMPARATOR: cmp.score_block(test, faults, column="raised_comparator", **common),
    }
    committed = json.loads((root / "reports/mv/anomaly_detection.json").read_text(encoding="utf-8"))[
        "evaluation"
    ]["test"]
    got = {
        "planted_faults": len(scored[DETECTOR]["headline"]),
        "detected": sum(r["detected"] for r in scored[DETECTOR]["headline"]),
        "judged_meter_days": sum(c["days"] for c in scored[DETECTOR]["clusters"]),
        "raised_meter_days": sum(c["raised"] for c in scored[DETECTOR]["clusters"]),
    }
    want = {
        "planted_faults": committed["planted_faults"],
        "detected": committed["detected"],
        "judged_meter_days": committed["fault_free"]["judged_meter_days"],
        "raised_meter_days": committed["fault_free"]["raised_meter_days"],
    }
    if got != want:
        msg = f"the shared scoring does not reproduce the committed detector report: {got} against {want}"
        raise SystemExit(msg)
    summary = cmp.summarise(scored)
    dev_scored = {
        DETECTOR: cmp.score_block(
            dev,
            faults,
            column="raised_detector",
            fit_end=fit_end,
            scoring_start=start,
            first=min(frame["day"]),
            last=dev_last,
        ),
        COMPARATOR: cmp.score_block(
            dev,
            faults,
            column="raised_comparator",
            fit_end=fit_end,
            scoring_start=start,
            first=min(frame["day"]),
            last=dev_last,
        ),
    }
    development = cmp.summarise(dev_scored)
    both = {}
    for r in scored[DETECTOR]["headline"]:
        other = next(
            x for x in scored[COMPARATOR]["headline"] if (x["fault"], x["meter"]) == (r["fault"], r["meter"])
        )
        both[f"{r['fault']} on {r['meter']}"] = {
            "judged_days": r["judged_days"],
            DETECTOR: {
                "detected": r["detected"],
                "delay_days": r["delay_days"],
                "raised_days": r["raised_days"],
            },
            COMPARATOR: {
                "detected": other["detected"],
                "delay_days": other["delay_days"],
                "raised_days": other["raised_days"],
            },
        }
    energy_gap = float((test["energy"] - test["actual"]).abs().max())
    return {
        "title": "Unexplained-energy detector against a same-weekday z-score comparator",
        "reproduce": COMMAND,
        "simulated": True,
        "test_from": TEST_FROM.isoformat(),
        "test_to": last.isoformat(),
        "development_period": [min(frame["day"]).isoformat(), dev_last.isoformat()],
        "comparator": {
            "rule": "raise a day when its energy is more than the threshold standard deviations above the mean of the same weekday of the previous eight weeks (at least four of them present)",  # noqa: E501
            "weeks": config.weeks,
            "min_weeks": config.min_weeks,
            "spread_floor_share_of_median_day": config.floor_share,
            "knows": "daily energy only: no weather, no calendar, no operating mode, no persistence rule",
            "threshold": threshold,
            "threshold_rule": "smallest value in 0.0 to 9.0 (step 0.1) with a false-alarm rate on fault-free development meter-months at or under the target",  # noqa: E501
            "target_false_alarm_rate": config.target_false_alarm,
            "threshold_target_reached": chosen["target_reached"],
            "development_meter_days": chosen["development_days"],
        },
        "test": {"summary": summary, "faults": both},
        "rows": _rows(summary, development),
        "development": {"summary": development},
        "faults_on_meters_the_detector_did_not_judge": _extra(
            scorings, series, faults, threshold, config, detector_config
        ),
        "checks": {
            "detector_reproduces_committed_report": got,
            "max_abs_gap_between_daily_energy_here_and_the_detectors_actual": energy_gap,
        },
        "threshold_table": chosen["table"],
    }


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{100.0 * v:.1f} %"


def _ci(v: list[float] | None) -> str:
    return "n/a" if v is None else f"{100.0 * v[0]:.1f} to {100.0 * v[1]:.1f} %"


def markdown(report: dict[str, Any]) -> str:
    s = report["test"]["summary"]
    c = report["comparator"]
    lines = [
        "# Unexplained-energy detector against a plain comparator",
        "",
        "Simulated data. Same meter-days, same scoring rule; the comparator's threshold was chosen on the "
        f"development days {report['development_period'][0]} to {report['development_period'][1]}, "
        f"the judged days from {report['test_from']} to {report['test_to']} were not read for it.",
        "",
        f"Comparator: {c['rule']}. It knows {c['knows']}. Threshold {c['threshold']} "
        f"(smallest with a development false-alarm rate at or under {_pct(c['target_false_alarm_rate'])}).",
        "",
        "| detector | faults found | detection (95 % exact) | median delay (d) | false-alarm days | rate | 95 % interval (meter-month bootstrap) |",  # noqa: E501
        "|---|---:|---|---:|---:|---:|---|",
    ]
    for name, d in s["detectors"].items():
        lines.append(
            f"| {name} | {d['detected']} of {d['faults']} | {_ci(d['detection_interval'])} | "
            f"{d['median_delay_days']} | {d['raised_days']} of {d['judged_days']} | "
            f"{_pct(d['false_alarm_rate'])} | {_ci(d['false_alarm_interval'])} |"
        )
    diff = s["false_alarm_difference"]
    lines += [
        "",
        f"False-alarm rate, comparator minus detector: {_pct(diff['value'])} ({_ci(diff['interval'])}), "
        f"over {s['meter_months']} fault-free meter-months resampled in pairs.",
        "",
        "| fault and meter | judged days | detector | comparator |",
        "|---|---:|---|---|",
    ]
    for key, v in report["test"]["faults"].items():
        a, b = v[DETECTOR], v[COMPARATOR]
        lines.append(
            f"| {key} | {v['judged_days']} | {'found' if a['detected'] else 'missed'}, delay {a['delay_days']}, "  # noqa: E501
            f"{a['raised_days']} days | {'found' if b['detected'] else 'missed'}, delay {b['delay_days']}, "
            f"{b['raised_days']} days |"
        )
    extra = report["faults_on_meters_the_detector_did_not_judge"]
    lines += ["", "## Meters the detector did not judge (baseline over the Guideline 14 limit)", ""]
    lines += ["| fault and meter | scored days | comparator |", "|---|---:|---|"]
    lines += [
        f"| {r['fault']} on {r['meter']} | {r['scored_days']} | "
        f"{'found' if r['detected'] else 'missed'}, delay {r['delay_days']}, {r['raised_days']} days |"
        for r in extra
    ]
    d = report["development"]["summary"]["detectors"]
    lines += ["", "## Development period (where the threshold was chosen)", ""]
    lines += ["| detector | false-alarm days | rate |", "|---|---:|---:|"]
    lines += [
        f"| {n} | {v['raised_days']} of {v['judged_days']} | {_pct(v['false_alarm_rate'])} |"
        for n, v in d.items()
    ]
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if the committed report is stale")
    args = parser.parse_args(argv)
    root = repo_root()
    report = build(root)
    text = json.dumps(report, indent=2) + "\n"
    md = markdown(report)
    json_path, md_path = root / f"{OUT}.json", root / f"{OUT}.md"
    if args.check:
        stale = not json_path.exists() or json_path.read_text(encoding="utf-8") != text
        if stale:
            sys.stderr.write(f"{json_path} is stale: run `{COMMAND}`\n")
            return 1
        return 0
    json_path.write_text(text, encoding="utf-8")
    md_path.write_text(md, encoding="utf-8")
    sys.stdout.write(f"{json_path}\n{md_path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
