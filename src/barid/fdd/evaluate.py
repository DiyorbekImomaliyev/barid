"""Score the rules on the LBNL single-duct AHU scenarios.

The protocol below was fixed after one smoke run of the rules (to check that they bind and
execute on the files) and before any score was computed. Neither it nor any threshold in
:mod:`barid.fdd.config` was changed after a score was seen; there is no training split
because nothing is fitted.

* **Unit: the operating day.** A local calendar day on which the supply fan ran for at least
  an hour. The faults in the files are present all year, so every operating day of a fault
  file is a fault day of its class and every operating day of the baseline is fault-free.
  Days are what a facilities team triages; scoring minutes would weight a fault by how long
  it happens to be visible rather than by whether it is found.
* **Alarm day.** A rule alarms on a day if one of its episodes is active on it, from the
  moment its persistence was met to the episode's end.
* **Diagnosis.** On an alarm day the predicted class is the diagnosis of the most specific
  rule that alarmed, in the fixed order of :data:`DIAGNOSIS_PRIORITY`: actuator feedback
  first (it names the component), then the APAR temperature rules, cooling capacity last (a
  symptom with many causes). Only rules with one of those diagnoses take part; zone,
  schedule, terminal-unit and plant rules address faults the dataset does not label and are
  reported separately.
* **Metrics.** Per fault class, precision, recall and F1 over the operating days of every
  scored file (one class against the rest). The false-alarm rate is the share of baseline
  operating days with any alarm. The confusion matrix counts days by file and predicted class.
* **Latency.** Operating hours from the first operating minute of the year to the first
  correct alarm, and, on each correctly diagnosed day, minutes from fan start to that alarm.
* **Ablation.** The same rules on a graph holding only the inventory's "basic" points (what a
  typical building automation system exposes). Rules that need the missing points simply do
  not bind; no rule is switched off by hand.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import numpy as np
import pandas as pd
import relate

from barid.fdd.binding import bind, rule_queries
from barid.fdd.config import FddConfig
from barid.fdd.engine import Detection, RunResult, run_rules
from barid.fdd.lbnl import (
    SCENARIOS,
    SDAHU_DIR,
    ZONE_SETPOINTS_C,
    Scenario,
    build_lbnl_graph,
    read_scenario,
    ttl_text,
)
from barid.fdd.modes import infer_step, step_minutes
from barid.fdd.rules import REGISTRY, Diagnosis
from barid.fdd.series import FrameSource
from barid.store import open_store

__all__ = [
    "CLASSES",
    "DIAGNOSIS_PRIORITY",
    "NO_FAULT",
    "SEASONS",
    "VARIANTS",
    "LbnlEvaluation",
    "ScenarioDays",
    "alarm_times",
    "class_metrics",
    "data_checks",
    "evaluate_lbnl",
    "operating_days",
    "predict",
    "score_days",
    "summarise",
]

DIAGNOSIS_PRIORITY: tuple[Diagnosis, ...] = (
    Diagnosis.COOLING_VALVE_STUCK,
    Diagnosis.COOLING_VALVE_LEAK,
    Diagnosis.OA_DAMPER,
    Diagnosis.TEMPERATURE_SENSOR,
    Diagnosis.COOLING_CAPACITY,
)
"""Scored diagnoses, most specific first; ties on a day resolve to the earliest in this list."""

NO_FAULT = "none"
FAN = "SF_SPD_DM"
MIN_OPERATING_MINUTES = 60.0
VARIANTS: dict[str, bool] = {"all_points": True, "basic_points": False}
"""Evaluation variants and whether the inventory's non-basic points are in the graph."""

SEASONS = ("DJF", "MAM", "JJA", "SON")
_SEASON = {month: SEASONS[(month % 12) // 3] for month in range(1, 13)}
_RULE_DIAGNOSIS: dict[str, Diagnosis] = {rule.id: rule.diagnosis for rule in REGISTRY}
CLASSES = (NO_FAULT, *(d.value for d in DIAGNOSIS_PRIORITY))
"""Columns of the confusion matrix."""


def _count(mask: object) -> int:
    return int(np.count_nonzero(np.asarray(mask, dtype=bool)))


def _ratio(numerator: float, denominator: float) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _daily_minutes(
    index: pd.DatetimeIndex, on: np.ndarray
) -> tuple[pd.DatetimeIndex, np.ndarray, np.ndarray]:
    """Local days of ``index``, the minutes ``on`` was true on each, and the first sample where it was."""
    codes, days = pd.factorize(index.normalize())
    minutes = np.bincount(codes, weights=on.astype(float), minlength=len(days)) * step_minutes(
        infer_step(index)
    )
    first = np.full(len(days), -1)
    hits = np.flatnonzero(on)
    seen, position = np.unique(codes[hits], return_index=True)
    first[seen] = hits[position]
    return pd.DatetimeIndex(days), minutes, first


def operating_days(fan: pd.Series, *, min_minutes: float = MIN_OPERATING_MINUTES) -> pd.DataFrame:
    """Each local day the fan ran at least ``min_minutes``: when it first started, and for how long."""
    index = pd.DatetimeIndex(fan.index)
    days, minutes, first = _daily_minutes(index, fan.fillna(0.0).to_numpy(dtype=float) > 0.5)
    keep = np.flatnonzero(minutes >= min_minutes)
    return pd.DataFrame({"operating_min": minutes[keep], "first_on": index[first[keep]]}, index=days[keep])


def alarm_times(detections: Iterable[Detection], days: pd.DatetimeIndex) -> pd.DataFrame:
    """For every rule and day, the first moment one of the rule's episodes was active (NaT if none).

    Several pieces of equipment bound to one rule share its column: a rule alarms on a day if
    it alarms on any of them.
    """
    first: dict[str, dict[pd.Timestamp, pd.Timestamp]] = {}
    for detection in detections:
        seen = first.setdefault(detection.binding.rule.id, {})
        for episode in detection.episodes:
            start = episode.detected_at
            day = start.normalize()
            while day <= episode.end:
                at = max(start, day)
                previous = seen.get(day)
                seen[day] = at if previous is None or at < previous else previous
                day = cast(pd.Timestamp, day + pd.Timedelta(days=1))
    columns = {
        rule: pd.Series(
            list(seen.values()), index=pd.DatetimeIndex(list(seen.keys())), dtype=days.dtype
        ).reindex(days)
        for rule, seen in first.items()
    }
    return pd.DataFrame(columns, index=days)


def _columns(alarms: pd.DataFrame, diagnosis: Diagnosis | None) -> list[str]:
    return [str(rule) for rule in alarms.columns if _RULE_DIAGNOSIS.get(str(rule)) is diagnosis]


def predict(alarms: pd.DataFrame) -> pd.Series:
    """The predicted class of each day under :data:`DIAGNOSIS_PRIORITY` (``none`` without an alarm)."""
    predicted = np.full(len(alarms), NO_FAULT, dtype=object)
    for diagnosis in reversed(DIAGNOSIS_PRIORITY):
        columns = _columns(alarms, diagnosis)
        if columns:
            predicted[alarms.loc[:, columns].notna().to_numpy().any(axis=1)] = diagnosis.value
    return pd.Series(predicted, index=alarms.index)


def _first_of(alarms: pd.DataFrame, diagnosis: Diagnosis | None) -> pd.Series:
    columns = _columns(alarms, diagnosis) if diagnosis else []
    if not columns:
        return pd.Series(pd.NaT, index=alarms.index, dtype=alarms.index.dtype)
    return pd.Series(alarms.loc[:, columns].min(axis=1), index=alarms.index, dtype=alarms.index.dtype)


@dataclass(frozen=True, slots=True)
class ScenarioDays:
    """One scenario's operating days with what the rules said about each."""

    scenario: Scenario
    variant: str
    days: pd.DataFrame
    """Per day: ``operating_min``, ``first_on``, ``truth``, ``predicted``, ``correct_at``, ``season``."""
    alarms: pd.DataFrame
    """Per day and rule: first moment the rule's alarm was active (NaT if it was not)."""
    result: RunResult

    @property
    def truth(self) -> str:
        return self.scenario.expected.value if self.scenario.expected else NO_FAULT

    def column(self, name: str) -> np.ndarray:
        return self.days[name].to_numpy()


def score_days(scenario: Scenario, variant: str, operating: pd.DataFrame, result: RunResult) -> ScenarioDays:
    """Label each operating day of one scenario with the truth and the rules' diagnosis."""
    index = pd.DatetimeIndex(operating.index)
    alarms = alarm_times(result.detections, index)
    scored = alarms.loc[:, [c for d in DIAGNOSIS_PRIORITY for c in _columns(alarms, d)]]
    truth = scenario.expected.value if scenario.expected else NO_FAULT
    days = operating.copy()
    days["truth"] = truth
    days["predicted"] = predict(scored)
    right = days["predicted"].to_numpy() == truth
    days["correct_at"] = _first_of(scored, scenario.expected).where(right)
    days["season"] = [_SEASON[int(month)] for month in index.month]
    return ScenarioDays(scenario, variant, days, alarms, result)


def class_metrics(runs: Sequence[ScenarioDays]) -> dict[str, dict[str, float | int | None]]:
    """Precision, recall and F1 for each fault class present in ``runs``, over all their days."""
    truth = np.concatenate([run.column("truth").astype(str) for run in runs])
    predicted = np.concatenate([run.column("predicted").astype(str) for run in runs])
    metrics: dict[str, dict[str, float | int | None]] = {}
    for name in (d.value for d in DIAGNOSIS_PRIORITY):
        support = _count(truth == name)
        if not support:
            continue
        tp = _count((truth == name) & (predicted == name))
        fp = _count((truth != name) & (predicted == name))
        fn = support - tp
        metrics[name] = {
            "support_days": support,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": _ratio(tp, tp + fp),
            "recall": _ratio(tp, tp + fn),
            "f1": _ratio(2 * tp, 2 * tp + fp + fn),
        }
    return metrics


def _latency(run: ScenarioDays) -> dict[str, object]:
    correct_at = pd.DatetimeIndex(run.days["correct_at"])
    first_on = pd.DatetimeIndex(run.days["first_on"])
    hit = np.flatnonzero(~correct_at.isna())
    if not len(hit):
        return {"first_correct_alarm": None, "operating_hours_to_first": None, "within_day_min": None}
    within = pd.TimedeltaIndex(correct_at[hit] - first_on[hit]).total_seconds().to_numpy() / 60.0
    before = float(run.column("operating_min").astype(float)[: hit[0]].sum())
    return {
        "first_correct_alarm": cast(pd.Timestamp, correct_at[int(hit[0])]).isoformat(),
        "operating_hours_to_first": round(float(before + within[0]) / 60.0, 1),
        "within_day_min": {
            "median": round(float(np.median(within)), 1),
            "p90": round(float(np.quantile(within, 0.9)), 1),
            "min": round(float(within.min()), 1),
            "days": len(within),
        },
    }


def _scenario_summary(run: ScenarioDays) -> dict[str, object]:
    predicted = run.column("predicted").astype(str)
    season = run.column("season").astype(str)
    alarmed, correct = _count(predicted != NO_FAULT), _count(predicted == run.truth)
    total = len(predicted)
    by_season = {
        name: _ratio(_count((season == name) & (predicted == run.truth)), _count(season == name))
        for name in SEASONS
        if _count(season == name)
    }
    summary: dict[str, object] = {
        "title": run.scenario.title,
        "file": run.scenario.file,
        "truth": run.truth,
        "operating_days": total,
        "alarm_days": alarmed,
        "alarm_rate": _ratio(alarmed, total),
        "correct_days": correct,
        "correct_rate": _ratio(correct, total),
        "confusion": {name: _count(predicted == name) for name in CLASSES},
        "correct_rate_by_season": by_season,
        "rule_alarm_days": {str(rule): _count(run.alarms[rule].notna()) for rule in run.alarms.columns},
        "unbound_rules": list(run.result.unbound),
    }
    if run.scenario.expected:
        summary["latency"] = _latency(run)
    return summary


def _variant_summary(runs: Sequence[ScenarioDays]) -> dict[str, object]:
    baseline = next(run for run in runs if run.scenario.expected is None)
    days = len(baseline.days)
    scored = [c for d in DIAGNOSIS_PRIORITY for c in _columns(baseline.alarms, d)]
    return {
        "bound_rules": sorted({d.binding.rule.id for run in runs for d in run.result.detections}),
        "false_alarm_rate": _ratio(_count(baseline.column("predicted") != NO_FAULT), days),
        "false_alarm_rate_by_rule": {
            rule: _ratio(_count(baseline.alarms[rule].notna()), days) for rule in scored
        },
        "classes": class_metrics(runs),
        "scenarios": {run.scenario.key: _scenario_summary(run) for run in runs},
    }


def _median_where(values: np.ndarray, mask: np.ndarray) -> float:
    return round(float(np.median(values[mask])), 3)


def data_checks(directory: Path = SDAHU_DIR, config: FddConfig | None = None) -> dict[str, object]:
    """Facts about the files that the protocol and the report rely on, measured rather than asserted."""
    config = config or FddConfig()
    zones = [f"ZONE_TEMP_{i}" for i in range(1, 6)]
    base = read_scenario(directory / "AHU_annual.csv", ["SYS_CTL", FAN, "SF_SPD", "OA_TEMP", *zones], si=True)
    index = pd.DatetimeIndex(base.index)
    on = base[FAN].to_numpy(dtype=float) > 0.5
    days, minutes, _ = _daily_minutes(index, on)
    weekdays = days.day_name().to_numpy().astype(str)
    hours = {
        name: round(float(minutes[weekdays == name].mean()) / 60.0, 1)
        for name in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    }
    floor = ZONE_SETPOINTS_C["heating_setpoint_c"] - config.zone.eps_t
    checks: dict[str, object] = {
        "first_timestamp": cast(pd.Timestamp, index[0]).isoformat(),
        "occupancy_signal_equals_fan_status": bool(
            np.array_equal(base["SYS_CTL"].to_numpy(), base[FAN].to_numpy())
        ),
        "supply_fan_speed_distinct_values": sorted({round(float(v), 3) for v in base["SF_SPD"].to_numpy()}),
        "mean_operating_hours_by_labelled_weekday": hours,
        "baseline_zone_temp_median_while_operating_c": {
            zone: _median_where(base[zone].to_numpy(dtype=float), on) for zone in zones
        },
        "baseline_share_of_operating_minutes_below_heating_setpoint_minus_eps_t": {
            zone: round(float(np.mean(base[zone].to_numpy(dtype=float)[on] < floor)), 3) for zone in zones
        },
    }
    files = {s.key: directory / s.file for s in SCENARIOS}
    if files["valve_leak"].exists():
        leak = read_scenario(files["valve_leak"], ["CHWC_VLV", "CHWC_VLV_DM", FAN])
        closed = (leak["CHWC_VLV_DM"].to_numpy() <= 0.0) & (leak[FAN].to_numpy() > 0.5)
        checks["valve_leak_position_when_commanded_closed"] = _median_where(
            leak["CHWC_VLV"].to_numpy(), closed
        )
    for key, column, name in (
        ("valve_stuck", "CHWC_VLV", "valve_stuck_position_median"),
        ("damper_stuck", "OA_DMPR", "damper_stuck_position_median"),
    ):
        if files[key].exists():
            frame = read_scenario(files[key], [column, FAN])
            checks[name] = _median_where(frame[column].to_numpy(), frame[FAN].to_numpy() > 0.5)
    if files["oa_bias"].exists():
        biased = read_scenario(files["oa_bias"], ["OA_TEMP"], si=True)
        diff = np.abs(biased["OA_TEMP"].to_numpy(dtype=float) - base["OA_TEMP"].to_numpy(dtype=float))
        checks["oa_bias_max_abs_difference_from_baseline_c"] = round(float(diff.max()), 4)
    return checks


@dataclass(frozen=True, slots=True)
class LbnlEvaluation:
    """Every scored run, by variant, with the configuration and the data checks behind them."""

    config: FddConfig
    runs: dict[str, list[ScenarioDays]]
    checks: dict[str, object] = field(default_factory=lambda: {})


def evaluate_lbnl(
    directory: Path = SDAHU_DIR,
    config: FddConfig | None = None,
    *,
    variants: Sequence[str] = tuple(VARIANTS),
) -> LbnlEvaluation:
    """Run every rule over every scored scenario file, for each graph variant, and label the days."""
    config = config or FddConfig()
    queries = rule_queries()
    ttl = ttl_text(directory)
    graphs: dict[str, relate.Connection] = {}
    columns: set[str] = {FAN}
    for variant in variants:
        db = open_store(":memory:")
        build_lbnl_graph(db, ttl, include_non_basic=VARIANTS[variant])
        graphs[variant] = db
        columns |= {stream for b in bind(db, REGISTRY, queries) for stream in b.roles.values()}
    runs: dict[str, list[ScenarioDays]] = {variant: [] for variant in variants}
    for scenario in SCENARIOS:
        if scenario.excluded:
            continue
        frame = read_scenario(directory / scenario.file, sorted(columns))
        source = FrameSource(frame)
        operating = operating_days(pd.Series(frame[FAN], index=frame.index))
        for variant, db in graphs.items():
            result = run_rules(db, source, config, queries=queries)
            runs[variant].append(score_days(scenario, variant, operating, result))
    return LbnlEvaluation(config, runs, data_checks(directory, config))


def summarise(evaluation: LbnlEvaluation) -> dict[str, Any]:
    """The evaluation as plain JSON-ready data: what ``reports/fdd/lbnl_eval.json`` holds."""
    scored = {r.id for r in REGISTRY if r.diagnosis in DIAGNOSIS_PRIORITY}
    others = sorted(
        {str(r) for runs in evaluation.runs.values() for run in runs for r in run.alarms.columns} - scored
    )
    return {
        "dataset": {
            "name": "LBNL FDD Data Sets, single-duct AHU (simulated)",
            "doi": "10.25984/1881324",
            "licence": "CC-BY-4.0",
            "simulated": True,
        },
        "protocol": {
            "unit": f"operating day: a local day with the supply fan on for at least "
            f"{MIN_OPERATING_MINUTES:.0f} min (timestamps are local standard time, UTC-6)",
            "diagnosis_priority": [d.value for d in DIAGNOSIS_PRIORITY],
            "fan_column": FAN,
            "excluded": {s.key: s.excluded for s in SCENARIOS if s.excluded},
            "unscored_rules": others,
            "notes": [
                "Faults are present all year in each file, so every operating day of a fault file is a "
                "fault day of its class.",
                "The four valve-leakage severities are byte-identical files (CRC check in the D004 manifest) "
                "and are scored once.",
                "Only temperature, valve, damper and fan points are bound; pressure and airflow points "
                "carry quality='unreliable' in the graph and no binding query selects them.",
                "Unscored rules address faults the dataset does not label; their alarm days are reported "
                "per scenario.",
            ],
        },
        "config": evaluation.config.model_dump(mode="json"),
        "data_checks": evaluation.checks,
        "variants": {name: _variant_summary(runs) for name, runs in evaluation.runs.items()},
    }
