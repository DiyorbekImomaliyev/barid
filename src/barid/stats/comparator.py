"""A deliberately simple comparator for the unexplained-energy detector, and the scoring both share.

The detector (``barid.mv.anomaly``) fits a calendar-aware weather baseline, calibrates a conformal
band and runs a CUSUM. This module is the plainest thing a facilities team might run instead: for
each day, compare its energy with the same weekday of the previous few weeks and raise the day
when the excess is more than ``threshold`` standard deviations. It exists to be beaten, or to say
that it was not.

It is evaluation code and never part of the product path. It reads daily energy only; it knows no
weather, no calendar and no operating mode. The runner that joins it to the detector's own judged
days is ``scripts/compare_unexplained_energy.py`` (``stats`` sits below ``mv`` and cannot import it).

Both detectors are scored by :func:`score_block`, one function over one table of
(meter, day, raised) rows, so the two are judged by the same rule on the same meter-days. Its fault
and false-alarm rules mirror ``barid.mv.anomaly``'s evaluation (a fault counts when any day of its
window is raised; a false alarm is a raised day in a whole fault-free meter-month); the runner
checks that, for the detector, the result equals the committed report.

The threshold is chosen once, on a development period that is disjoint from the judged test days.
"""

from __future__ import annotations

import calendar
import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

import numpy as np
import pandas as pd

from barid.stats.report import LEVEL, SEED, exact_interval

__all__ = [
    "COMPARATOR_NAME",
    "FAULT_GRACE_DAYS",
    "THRESHOLD_GRID",
    "ComparatorConfig",
    "Fault",
    "choose_threshold",
    "daily_energy",
    "same_weekday_z",
    "score_block",
    "summarise",
]

COMPARATOR_NAME = "same-weekday rolling z-score"
FAULT_GRACE_DAYS = 7
"""Days after a fault window in which a raised day is still not counted as a false alarm."""
MIN_WHOLE_MONTH = 0.9
"""A meter-month counts as fault-free evidence only if at least this share of its days was judged."""
THRESHOLD_GRID = tuple(round(0.1 * i, 1) for i in range(0, 91))
"""Thresholds tried when choosing on the development period: 0.0 to 9.0 standard deviations."""


@dataclass(frozen=True, slots=True)
class ComparatorConfig:
    """Everything the comparator needs to know, fixed before it sees a judged day."""

    weeks: int = 8
    """Same weekdays looked back over: the previous eight."""
    min_weeks: int = 4
    """Fewest of those that must exist for a day to get a score."""
    floor_share: float = 0.10
    """Standard-deviation floor, as a share of the median day's energy over the meter's first days."""
    floor_days: int = 190
    """How many first days of the series set that median (the detector's own fit window)."""
    target_false_alarm: float = 0.05
    """The false-alarm rate on fault-free development days the threshold is chosen to stay under."""


@dataclass(frozen=True, slots=True)
class Fault:
    """A planted fault: its window and the meters it can show on."""

    id: str
    start: dt.date
    end: dt.date
    meters: tuple[str, ...]


def daily_energy(hourly: pd.Series, tz: str | None = None) -> pd.Series:
    """Energy per local day, from an hourly series; a day without all 24 hours is dropped."""
    index = pd.DatetimeIndex(hourly.index)
    local = index.tz_convert(tz) if (tz is not None and index.tz is not None) else index
    days = (
        pd.DatetimeIndex(local.normalize()).tz_localize(None) if local.tz is not None else local.normalize()
    )
    frame = pd.DataFrame({"v": hourly.to_numpy(dtype=float), "day": days}).dropna()
    sums = cast("pd.Series", frame.groupby("day")["v"].sum())
    counts = cast("pd.Series", frame.groupby("day")["v"].count())
    keep = np.asarray(counts == 24, dtype=bool)
    return pd.Series(np.asarray(sums, dtype=float)[keep], index=pd.DatetimeIndex(sums.index[keep]))


def same_weekday_z(daily: pd.Series, config: ComparatorConfig | None = None) -> pd.Series:
    """Each day's z-score against the same weekday of the previous ``weeks`` weeks.

    A day's reference uses earlier days only. NaN where fewer than ``min_weeks`` of those weeks
    exist. The spread is floored (``floor_share`` of the median day of the first ``floor_days``
    days) so a flat run of identical days cannot turn noise into a huge score.
    """
    config = config or ComparatorConfig()
    index = pd.DatetimeIndex(daily.index)
    values = daily.to_numpy(dtype=float)
    floor_window = values[: config.floor_days]
    floor = config.floor_share * float(np.median(floor_window)) if floor_window.size else 0.0
    position = {day: i for i, day in enumerate(index)}
    scores = np.full(values.size, np.nan)
    for i, day in enumerate(index):
        history = [
            values[j]
            for w in range(1, config.weeks + 1)
            if (j := position.get(day - pd.Timedelta(days=7 * w))) is not None
        ]
        if len(history) < config.min_weeks:
            continue
        reference = np.asarray(history, dtype=float)
        spread = max(float(reference.std(ddof=1)), floor, 1e-9)
        scores[i] = (values[i] - float(reference.mean())) / spread
    return pd.Series(scores, index=index)


def _month_groups(days: Sequence[dt.date]) -> dict[tuple[int, int], list[dt.date]]:
    out: dict[tuple[int, int], list[dt.date]] = {}
    for day in days:
        out.setdefault((day.year, day.month), []).append(day)
    return out


def score_block(
    rows: pd.DataFrame,
    faults: Sequence[Fault],
    *,
    fit_end: Mapping[str, dt.date],
    scoring_start: Mapping[str, dt.date],
    first: dt.date,
    last: dt.date,
    column: str = "raised",
) -> dict[str, Any]:
    """Detection and false alarms of one set of raised days over the days ``first`` to ``last``.

    ``rows`` has a ``meter``, a ``day`` (``datetime.date``) and a boolean ``column`` for every
    judged meter-day. Detection: each (fault, meter) whose window starts in the block, whose meter
    has judged days in the window, and that the baseline had not already seen (the fault starts
    on or after the meter's ``fit_end``). False alarms: raised days in whole meter-months of the
    block that no fault (plus the grace) touches and that were at least 90 % judged.
    """
    by_meter = {str(m): g for m, g in rows.groupby("meter")}
    detection: list[dict[str, Any]] = []
    for fault in (f for f in faults if first <= f.start <= last):
        for meter in fault.meters:
            mine = by_meter.get(str(meter))
            if mine is None:
                continue
            window = [
                (d, bool(r))
                for d, r in zip(mine["day"], mine[column], strict=True)
                if fault.start <= d <= fault.end
            ]
            if not window:
                continue
            raised = sorted(d for d, r in window if r)
            first_raised = raised[0] if raised else None
            detection.append(
                {
                    "fault": fault.id,
                    "meter": str(meter),
                    "judged_days": len(window),
                    "raised_days": len(raised),
                    "detected": bool(raised),
                    "delay_days": None if first_raised is None else (first_raised - fault.start).days,
                    "learned_by_baseline": fault.start < fit_end[str(meter)],
                }
            )
    headline = [r for r in detection if not r["learned_by_baseline"]]
    clusters: list[dict[str, Any]] = []
    for meter, table in by_meter.items():
        mine_faults = [f for f in faults if meter in f.meters]
        days = [d for d in table["day"] if first <= d <= last]
        flags = dict(zip(table["day"], table[column], strict=True))
        for (year, month), month_days in _month_groups(days).items():
            start = dt.date(year, month, 1)
            end = dt.date(year, month, calendar.monthrange(year, month)[1])
            whole = start >= max(first, scoring_start[meter]) and end <= last
            touched = any(
                start <= f.end + dt.timedelta(days=FAULT_GRACE_DAYS) and end >= f.start for f in mine_faults
            )
            if not whole or touched or len(month_days) < MIN_WHOLE_MONTH * ((end - start).days + 1):
                continue
            clusters.append(
                {
                    "meter": meter,
                    "month": f"{year}-{month:02d}",
                    "days": len(month_days),
                    "raised": int(sum(bool(flags[d]) for d in month_days)),
                }
            )
    return {"detection": detection, "headline": headline, "clusters": clusters}


def choose_threshold(
    z: pd.DataFrame,
    faults: Sequence[Fault],
    *,
    fit_end: Mapping[str, dt.date],
    scoring_start: Mapping[str, dt.date],
    first: dt.date,
    last: dt.date,
    target: float,
) -> dict[str, Any]:
    """The smallest threshold whose false-alarm rate on the development period is at most ``target``.

    ``z`` has ``meter``, ``day`` and ``z``. Nothing after ``last`` is read, so the choice cannot
    see the test days. If no threshold in the grid reaches the target, the largest is taken and
    the result says so.
    """
    table: list[dict[str, Any]] = []
    chosen: float | None = None
    for threshold in THRESHOLD_GRID:
        rows = z.assign(raised=(z["z"] > threshold).to_numpy())
        block = score_block(
            rows, faults, fit_end=fit_end, scoring_start=scoring_start, first=first, last=last
        )
        days = sum(c["days"] for c in block["clusters"])
        raised = sum(c["raised"] for c in block["clusters"])
        rate = raised / days if days else float("nan")
        table.append({"threshold": threshold, "false_alarm_rate": rate, "days": days})
        if chosen is None and days and rate <= target:
            chosen = threshold
    reached = chosen is not None
    return {
        "threshold": chosen if chosen is not None else THRESHOLD_GRID[-1],
        "target_reached": reached,
        "development_days": table[0]["days"] if table else 0,
        "table": table,
    }


def _rate(clusters: Sequence[Mapping[str, Any]], pick: np.ndarray) -> float:
    days = sum(clusters[i]["days"] for i in pick)
    return sum(clusters[i]["raised"] for i in pick) / days if days else float("nan")


def summarise(scored: Mapping[str, dict[str, Any]], *, draws: int = 2000, seed: int = SEED) -> dict[str, Any]:
    """Side by side: detection with exact intervals, false alarms with cluster-bootstrap intervals.

    ``scored`` maps a detector name to the output of :func:`score_block` over the same rows. Days of
    one meter-month are resampled together (they are not independent), and the same meter-months are
    drawn for every detector, so the difference between two detectors has its own paired interval.
    """
    names = list(scored)
    reference = scored[names[0]]["clusters"]
    for name in names:
        if [(c["meter"], c["month"], c["days"]) for c in scored[name]["clusters"]] != [
            (c["meter"], c["month"], c["days"]) for c in reference
        ]:
            msg = f"{name} was not scored on the same meter-months"
            raise ValueError(msg)
    rng = np.random.default_rng(seed)
    n = len(reference)
    picks = [rng.integers(0, n, n) for _ in range(draws)] if n else []
    out: dict[str, Any] = {"detectors": {}, "meter_months": n}
    tail = 100.0 * (1.0 - LEVEL) / 2.0
    boot: dict[str, np.ndarray] = {}
    for name in names:
        block = scored[name]
        head = block["headline"]
        found = sum(r["detected"] for r in head)
        low, high = exact_interval(found, len(head)) if head else (float("nan"), float("nan"))
        delays = sorted(r["delay_days"] for r in head if r["delay_days"] is not None)
        cl = block["clusters"]
        days = sum(c["days"] for c in cl)
        raised = sum(c["raised"] for c in cl)
        rates = np.array([_rate(cl, p) for p in picks]) if n else np.array([])
        boot[name] = rates
        out["detectors"][name] = {
            "faults": len(head),
            "detected": int(found),
            "detection_rate": found / len(head) if head else None,
            "detection_interval": [low, high],
            "median_delay_days": float(np.median(delays)) if delays else None,
            "judged_days": days,
            "raised_days": raised,
            "false_alarm_rate": raised / days if days else None,
            "false_alarm_interval": [
                float(np.percentile(rates, tail)),
                float(np.percentile(rates, 100.0 - tail)),
            ]
            if rates.size
            else None,
        }
    if len(names) == 2 and n:
        diff = boot[names[1]] - boot[names[0]]
        out["false_alarm_difference"] = {
            "second_minus_first": [names[1], names[0]],
            "value": out["detectors"][names[1]]["false_alarm_rate"]
            - out["detectors"][names[0]]["false_alarm_rate"],
            "interval": [float(np.percentile(diff, tail)), float(np.percentile(diff, 100.0 - tail))],
        }
    out["bootstrap"] = {"draws": draws, "seed": seed, "unit": "meter-month", "level": LEVEL}
    return out
