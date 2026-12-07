"""Evaluation reports that cut across models: results by slice, leakage checks and the Ramadan load shape.

Every figure here is derived from files the project already commits (``reports/**``), so the report
is cheap to regenerate and no model is fitted twice. It writes three reports under ``reports/ml/``:

``slices``
    each model's headline metric by building type, season, day type and data source, with an
    interval and the count behind it. A slice with fewer than :data:`SMALL_SLICE` units is marked
    small, never dropped. A cut the committed report does not hold is listed as a gap, never
    estimated.
``leakage``
    the checks on the committed reports that back ``tests/test_leakage.py`` (time order of the
    placebo units, leave-one-site-out bookkeeping, what the calibrated interval does when the
    subject's own weather pair is left out).
``ramadan``
    the Ramadan load shape: what the check on real meters needs and, when no such meters are in the
    data manifests, a statement that it was not run.

Regenerate with ``uv run python -m barid.stats.report`` (it never writes outside ``reports/ml/``).
Intervals: exact (Clopper-Pearson) for a share, percentile bootstrap (fixed seed) for a median.
Units of one slice are not independent (they share a weather year or a site), so an interval is a
statement about the spread of the units, not a guarantee for the next building.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import math
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, cast

import numpy as np
import numpy.typing as npt
import pandas as pd
from scipy import stats

from barid.paths import repo_root

__all__ = [
    "BOOTSTRAP_DRAWS",
    "OUT_DIR",
    "SMALL_SLICE",
    "bootstrap_interval",
    "build_fault_cost",
    "build_leakage",
    "build_ramadan",
    "build_slices",
    "conformal_quantiles",
    "exact_interval",
    "main",
    "ramadan_shape",
    "write_reports",
]

SMALL_SLICE = 30
"""A slice with fewer units than this is marked ``small``: its interval is wide and its rate unstable."""
BOOTSTRAP_DRAWS = 2000
SEED = 20250101
LEVEL = 0.95
STORED_ROUNDING_KWH = 0.5
"""A stored interval is rounded to 0.1 kWh and read back through a ratio: ends within this agree."""
OUT_DIR = Path("reports") / "ml"
COMMAND = "uv run python -m barid.stats.report"

FloatArray = npt.NDArray[np.float64]
Json = dict[str, Any]

_BDG2_QUALITY = "reports/mv/bdg2_baseline_quality.json"
_BDG2_CALIBRATION = "reports/mv/calibration/bdg2_calibration.json"
_BDG2_METERS = "reports/mv/calibration/bdg2_calibration_meters.csv"
_PLACEBO_UNITS = "reports/mv/calibration/placebo_calibration_units.csv"
_PLACEBO_REPORT = "reports/mv/calibration/placebo_calibration.json"
_ANOMALY = "reports/mv/anomaly_detection.json"
_FEDERATED = "reports/fl/results.json"
_CAMPUS_FIXES = ("I1", "I2")
_FEDERATED_METHODS = {
    "local_lgbm": "Local LightGBM",
    "fedavg": "FedAvg",
    "clustered_fedavg": "Clustered FedAvg",
    "clustered_ft": "Clustered FedAvg + fine-tune",
}
_SEASONS = ("summer", "shoulder", "winter")
_DAY_TYPES = ("ramadan", "eid_and_holidays", "weekend")


# --- Intervals ----------------------------------------------------------------------------------


def exact_interval(successes: int, trials: int, level: float = LEVEL) -> tuple[float, float]:
    """Clopper-Pearson interval for a share, as fractions."""
    if trials <= 0:
        return (0.0, 1.0)
    tail = (1.0 - level) / 2.0
    low = 0.0 if successes == 0 else float(stats.beta.ppf(tail, successes, trials - successes + 1))
    high = (
        1.0 if successes == trials else float(stats.beta.ppf(1.0 - tail, successes + 1, trials - successes))
    )
    return (low, high)


def bootstrap_interval(
    values: Sequence[float] | FloatArray, *, level: float = LEVEL, seed: int = SEED
) -> tuple[float, float]:
    """Percentile bootstrap interval of the median (fixed seed, so a rerun gives the same bytes)."""
    data = np.asarray(values, dtype=float)
    if data.size == 0:
        return (math.nan, math.nan)
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, data.size, size=(BOOTSTRAP_DRAWS, data.size))
    medians = np.median(data[picks], axis=1)
    tail = 100.0 * (1.0 - level) / 2.0
    return (float(np.percentile(medians, tail)), float(np.percentile(medians, 100.0 - tail)))


def conformal_quantiles(
    errors: Sequence[float] | FloatArray, alpha: float = 0.10
) -> tuple[float, float] | None:
    """The split-conformal quantile pair of signed errors (the rule of ``barid.mv.calibrate``).

    ``None`` when there are too few units for the level: a 90 % interval needs 19.
    """
    ordered = np.sort(np.asarray(errors, dtype=float))
    n = int(ordered.size)
    lo_rank, hi_rank = math.floor((n + 1) * alpha / 2.0), math.ceil((n + 1) * (1.0 - alpha / 2.0))
    if lo_rank < 1 or hi_rank > n:
        return None
    return (float(ordered[lo_rank - 1]), float(ordered[hi_rank - 1]))


# --- Reading the committed reports --------------------------------------------------------------


def _json(root: Path, relative: str) -> Json:
    return cast("Json", json.loads((root / relative).read_text(encoding="utf-8")))


def _csv(root: Path, relative: str) -> list[dict[str, str]]:
    with (root / relative).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _round(value: float, digits: int = 2) -> float:
    return round(value, digits)


def _row(  # noqa: PLR0917
    model: str,
    source: str,
    kind: str,
    name: str,
    n: int,
    unit: str,
    metric: str,
    value: float,
    low: float,
    high: float,
    interval: str,
    *,
    note: str = "",
) -> Json:
    row: Json = {
        "model": model,
        "data_source": source,
        "kind": kind,
        "slice": name,
        "n": n,
        "unit": unit,
        "metric": metric,
        "value": _round(value),
        "low": _round(low),
        "high": _round(high),
        "interval": interval,
        "small": n < SMALL_SLICE,
    }
    if note:
        row["note"] = note
    return row


def _share_row(  # noqa: PLR0917
    model: str, source: str, kind: str, name: str, hit: int, n: int, unit: str, metric: str, note: str = ""
) -> Json:
    low, high = exact_interval(hit, n)
    return _row(
        model,
        source,
        kind,
        name,
        n,
        unit,
        metric,
        100.0 * hit / max(n, 1),
        100.0 * low,
        100.0 * high,
        "exact 95 %",
        note=note,
    )


def _median_row(  # noqa: PLR0917
    model: str,
    source: str,
    kind: str,
    name: str,
    values: Sequence[float],
    unit: str,
    metric: str,
    note: str = "",
) -> Json:
    low, high = bootstrap_interval(values)
    return _row(
        model,
        source,
        kind,
        name,
        len(values),
        unit,
        metric,
        float(np.median(values)) if len(values) else math.nan,
        low,
        high,
        "bootstrap 95 % of the median",
        note=note,
    )


def _use_of(meter: str) -> str:
    """The BDG2 meter name is ``<site>_<primary use>_<building>``."""
    parts = meter.split("_")
    return parts[1] if len(parts) > 2 else "unknown"


def _towt_on_real_meters(root: Path) -> list[Json]:
    model, source = "savings baseline (TOWT)", "BDG2 real chilled-water meters"
    meters = _json(root, _BDG2_QUALITY)["meters"]
    rows: list[Json] = []
    groups: dict[tuple[str, str], list[Json]] = defaultdict(list)
    for m in meters:
        groups[("data source", "all sites")].append(m)
        if m["site"] in {"Fox", "Bull", "Panther"}:
            groups[("data source", "hot sites (Fox, Bull, Panther)")].append(m)
        groups[("site", m["site"])].append(m)
        groups[("building type", _use_of(m["meter"]))].append(m)
    for (kind, name), members in sorted(groups.items()):
        passed = sum(1 for m in members if m["test_meets_g14"])
        rows.append(
            _share_row(
                model,
                source,
                kind,
                name,
                passed,
                len(members),
                "meters",
                "share meeting Guideline 14 hourly limits on the year after the fit (%)",
            )
        )
        rows.append(
            _median_row(
                model,
                source,
                kind,
                name,
                [float(m["test_cv_rmse_pct"]) for m in members if m["test_cv_rmse_pct"] is not None],
                "meters",
                "median CV(RMSE) on the year after the fit (%)",
            )
        )
    return rows


def _interval_on_real_meters(root: Path) -> list[Json]:
    model, source = "calibrated interval", "BDG2 real chilled-water meters"
    rows: list[Json] = []
    meters = _csv(root, _BDG2_METERS)
    groups: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for m in meters:
        groups[("data source", "all hot-site meters")].append(m)
        groups[("site", m["site"])].append(m)
        groups[("building type", _use_of(m["meter"]))].append(m)
    for (kind, name), members in sorted(groups.items()):
        covered = sum(1 for m in members if m["loso_covered"] == "True")
        rows.append(
            _share_row(
                model,
                source,
                kind,
                name,
                covered,
                len(members),
                "meters",
                "90 % interval covers the zero saving, leaving the meter's site out (%)",
            )
        )
        rows.append(
            _median_row(
                model,
                source,
                kind,
                name,
                [abs(float(m["error_pct"])) for m in members],
                "meters",
                "median absolute year-to-year error of a no-fix saving (%)",
            )
        )
    return rows


def _window_label(window: str) -> str:
    return "whole year, every hour" if window == "every hour, every day" else window


def _interval_on_twins(root: Path) -> list[Json]:
    model, source = "calibrated interval", "simulated twins' no-fix placebo units"
    units = _csv(root, _PLACEBO_UNITS)
    rows: list[Json] = []
    groups: dict[tuple[str, str], list[float]] = defaultdict(list)
    for u in units:
        error = abs(float(u["error_pct"]))
        whole = u["window"] == "every hour, every day"
        if whole:
            groups[("data source", "all simulated placebo units")].append(error)
            groups[("building type", f"{u['twin']} {u['role'].replace('_', ' ')}")].append(error)
        else:
            groups[("day type", f"{u['role'].replace('_', ' ')}: {_window_label(u['window'])}")].append(error)
    for (kind, name), values in sorted(groups.items()):
        rows.append(
            _median_row(
                model,
                source,
                kind,
                name,
                values,
                "units (a meter and a weather-year pair)",
                "median absolute error of a no-fix saving (%)",
                note="units of one weather pair share the weather, so they are not independent",
            )
        )
    coverage = _json(root, _PLACEBO_REPORT)
    for window in coverage["windows"]:
        for group, cell in sorted(window["by_group"].items()):
            if not cell.get("validated"):
                continue
            kind = "building type" if window["key"] == "every hour, every day" else "day type"
            label = (
                group
                if kind == "building type"
                else f"{group.split(' ', 1)[1].replace('_', ' ')}: {window['key']}"
            )
            rows.append(
                _share_row(
                    model,
                    source,
                    kind,
                    label,
                    int(cell["covered"]),
                    int(cell["units"]),
                    "units",
                    "90 % interval covers the zero saving, leaving the weather pair out (%)",
                )
            )
    return rows


def _anomaly(root: Path) -> list[Json]:
    model, source = "unexplained-energy detector", "simulated campus, fault-free meter-days"
    report = _json(root, _ANOMALY)
    test = report["evaluation"]["test"]
    rows: list[Json] = []
    for name, cell in test["fault_free"]["by_slice"].items():
        kind = "data source" if name == "all" else "season" if name in _SEASONS else "day type"
        rows.append(
            _share_row(
                model,
                source,
                kind,
                name,
                int(cell["events"]),
                int(cell["days"]),
                "judged meter-days",
                "false-alarm days (%)",
                note="all slices overlap: a Ramadan day can also be a weekend day",
            )
        )
    faults = test["faults"]
    judged = [f for f in faults if f["judged_days"] > 0]
    by_kind: dict[str, list[Json]] = defaultdict(list)
    for f in judged:
        by_kind[str(f["kind"])].append(f)
    for kind_name, members in sorted(by_kind.items()):
        rows.append(
            _share_row(
                model,
                "simulated campus, planted faults",
                "fault kind",
                kind_name.replace("_", " "),
                sum(1 for f in members if f["detected"]),
                len(members),
                "judged fault-meter pairs",
                "planted faults found (%)",
            )
        )
    return rows


def _federated(root: Path) -> list[Json]:
    model, source = "federated forecaster", "BDG2 real chilled-water meters"
    report = _json(root, _FEDERATED)
    seeds = len(report["seeds"])
    meters = {c["id"]: int(c["meters"]) for c in report["clients"]}
    rows: list[Json] = []
    for method, label in _FEDERATED_METHODS.items():
        for client, cell in report["temporal"][method]["per_client"].items():
            value, spread = float(cell["cv_rmse"]), float(cell["cv_rmse_sd"])
            rows.append(
                _row(
                    f"{model} - {label}",
                    source,
                    "building type" if client.endswith(("_edu", "_other")) else "data source",
                    client,
                    meters[client],
                    "meters",
                    "median CV(RMSE) over the client's meters, test year 2017 (%)",
                    value,
                    value - spread,
                    value + spread,
                    f"mean plus or minus one sd over {seeds} seeds",
                    note="a client is one site and use group; the interval is seed spread only",
                )
            )
    return rows


def _gaps() -> list[Json]:
    def gap(model: str, kind: str, reason: str) -> Json:
        return {"model": model, "kind": kind, "status": "not reported", "reason": reason}

    return [
        gap("savings baseline (TOWT)", "season", "its committed reports score one whole year per meter"),
        gap("savings baseline (TOWT)", "day type", "its committed reports score one whole year per meter"),
        gap("calibrated interval", "season", "the placebo windows are day-type windows over a whole year"),
        gap(
            "calibrated interval",
            "day type",
            "no window isolates Ramadan or weekends alone: the campus windows are the fix's own day types",
        ),
        gap(
            "unexplained-energy detector",
            "building type",
            "the committed report counts alarms per meter, not by building use",
        ),
        gap("federated forecaster", "season", "the committed report keeps annual scores per client"),
        gap("federated forecaster", "day type", "the committed report keeps annual scores per client"),
        gap("day-shape vectors", "all", "a descriptor, not a predictor: it has no metric to cut"),
        gap("search vectors", "all", "a hashing function, not a learned model: it has no metric to cut"),
    ]


def build_slices(root: Path | None = None) -> Json:
    """Every model's metric by slice, from the committed reports."""
    base = root or repo_root()
    rows = [
        *_towt_on_real_meters(base),
        *_interval_on_real_meters(base),
        *_interval_on_twins(base),
        *_anomaly(base),
        *_federated(base),
    ]
    return {
        "title": "Results by slice",
        "reproduce": COMMAND,
        "small_slice_below": SMALL_SLICE,
        "bootstrap": {"draws": BOOTSTRAP_DRAWS, "seed": SEED, "level": LEVEL},
        "sources": [
            _BDG2_QUALITY,
            _BDG2_CALIBRATION,
            _BDG2_METERS,
            _PLACEBO_UNITS,
            _PLACEBO_REPORT,
            _ANOMALY,
            _FEDERATED,
        ],
        "rows": rows,
        "gaps": _gaps(),
    }


# --- Leakage checks on the committed reports ----------------------------------------------------


def _check(check_id: str, model: str, claim: str, passed: bool, evidence: str) -> Json:
    return {"id": check_id, "model": model, "claim": claim, "passed": bool(passed), "evidence": evidence}


def _interval(saved: float, baseline: float, bounds: tuple[float, float]) -> tuple[float, float]:
    fraction, (q_lo, q_hi) = saved / baseline, bounds
    return ((fraction - q_hi) * baseline, (fraction - q_lo) * baseline)


def _own_pair_sensitivity(root: Path, fix: str, units: Sequence[Mapping[str, str]]) -> Json:
    """The campus fix's interval again, with the units of its own weather pair left out."""
    report = _json(root, f"reports/mv/campus_{fix}.json")
    first, last = report["reporting_window"]
    window = f"{report['plan']['window_key']}, days {first[5:]}..{last[5:]}"
    role = report["plan"]["calibration"].split()[1]
    pair = f"{report['baseline_window'][0][:4]}-{first[:4]}"
    inside = [u for u in units if u["twin"] == "campus" and u["role"] == role and u["window"] == window]
    kept = [u for u in inside if f"{u['fit_year']}-{u['predict_year']}" != pair]
    both = [
        _interval(report["saved_kwh"], report["baseline_kwh"], bounds)
        for bounds in (
            conformal_quantiles([float(u["error_pct"]) / 100.0 for u in inside]),
            conformal_quantiles([float(u["error_pct"]) / 100.0 for u in kept]),
        )
        if bounds is not None
    ]
    truth = float(report["true_saved_kwh"])
    stored = [float(report["headline"]["low_kwh"]), float(report["headline"]["high_kwh"])]
    stored_units = int(report["outcome"]["n_calibration"])
    without = both[1] if len(both) == 2 else None
    return {
        "intervention": fix,
        "weather_pair_of_the_fix": pair,
        "units_in_calibration": len(inside),
        "units_in_the_fix_pair": len(inside) - len(kept),
        "units_the_stored_interval_used": stored_units,
        "stored_interval_kwh": stored,
        "stored_interval_is_without_own_pair": bool(
            without is not None
            and stored_units == len(kept)
            and all(abs(a - b) <= STORED_ROUNDING_KWH for a, b in zip(stored, without, strict=True))
        ),
        "interval_kwh": [_round(both[0][0], 1), _round(both[0][1], 1)] if both else None,
        "interval_without_own_pair_kwh": [_round(both[1][0], 1), _round(both[1][1], 1)]
        if len(both) == 2
        else None,
        "true_saved_kwh": _round(truth, 1),
        "truth_inside_without_own_pair": bool(len(both) == 2 and both[1][0] <= truth <= both[1][1]),
    }


def build_leakage(root: Path | None = None) -> Json:
    """Checks on the committed reports; the code-level checks are in ``tests/test_leakage.py``."""
    base = root or repo_root()
    checks: list[Json] = []
    calibration = _json(base, _BDG2_CALIBRATION)
    pooled = int(calibration["coverage"]["pooled"]["units"])
    sites = calibration["coverage"]["by_site"]
    left = {s: (int(c["units"]), int(c["calibration_units"])) for s, c in sorted(sites.items())}
    checks.append(
        _check(
            "bdg2-loso-bookkeeping",
            "calibrated interval",
            "each site's interval is calibrated on the other sites' meters only",
            all(calibrated == pooled - held for held, calibrated in left.values()),
            "calibration units = all units - held-out units: "
            + ", ".join(f"{s} {c} = {pooled} - {h}" for s, (h, c) in left.items()),
        )
    )
    meters = _csv(base, _BDG2_METERS)
    consistent = all(
        (m["loso_covered"] == "True")
        == (float(m["loso_q_lo_pct"]) <= float(m["error_pct"]) <= float(m["loso_q_hi_pct"]))
        for m in meters
    )
    one_pair = {
        s: {(m["loso_q_lo_pct"], m["loso_q_hi_pct"]) for m in meters if m["site"] == s} for s in sites
    }
    checks.append(
        _check(
            "bdg2-loso-per-meter",
            "calibrated interval",
            "a held-out meter is judged by its site's leave-out interval, and that interval is one per site",
            consistent and all(len(v) == 1 for v in one_pair.values()),
            f"{len(meters)} meters: covered flag matches the interval; one interval per site",
        )
    )
    units = _csv(base, _PLACEBO_UNITS)
    ordered = all(int(u["predict_year"]) == int(u["fit_year"]) + 1 for u in units)
    checks.append(
        _check(
            "placebo-time-order",
            "savings baseline (TOWT)",
            "every placebo unit is fitted on the year before the year it is scored on",
            ordered,
            f"{len(units)} unit-window rows, fit year + 1 = predict year in every one",
        )
    )
    reports = [_json(base, f"reports/mv/campus_{fix}.json") for fix in _CAMPUS_FIXES]
    windows_ok = all(r["baseline_window"][1] < r["reporting_window"][0] for r in reports)
    checks.append(
        _check(
            "mv-windows",
            "savings baseline (TOWT)",
            "the baseline period of each campus fix ends before its reporting period starts",
            windows_ok,
            "; ".join(
                f"{r['intervention']}: {r['baseline_window'][1]} < {r['reporting_window'][0]}"
                for r in reports
            ),
        )
    )
    sensitivity = [_own_pair_sensitivity(base, fix, units) for fix in _CAMPUS_FIXES]
    checks.append(
        _check(
            "calibration-own-pair",
            "calibrated interval",
            "no unit of the fix's own weather pair calibrates its interval",
            all(s["stored_interval_is_without_own_pair"] for s in sensitivity),
            "see own_pair_sensitivity: the stored interval equals the one computed without the pair",
        )
    )
    return {
        "title": "Leakage checks on the committed reports",
        "reproduce": COMMAND,
        "simulated": True,
        "checks": checks,
        "own_pair_sensitivity": sensitivity,
        "code_level_guards": "tests/test_leakage.py (each guard also has a planted-leak case that must fail)",
    }


# --- Ramadan load shape --------------------------------------------------------------------------


def _daily_matrix(load: pd.Series) -> pd.DataFrame:
    """Complete days only: one row per local day, one column per hour."""
    stamps = pd.DatetimeIndex(load.index)
    table = pd.DataFrame({"v": load.to_numpy(dtype=float), "day": stamps.normalize(), "hour": stamps.hour})
    wide = table.pivot_table(index="day", columns="hour", values="v", aggfunc="mean")
    return wide.reindex(columns=range(24)).dropna()


def _ratio_interval(a: FloatArray, b: FloatArray, seed: int = SEED) -> tuple[float, float, float]:
    """Mean(a) / mean(b) and its percentile bootstrap interval over days."""
    rng = np.random.default_rng(seed)
    draws = np.empty(BOOTSTRAP_DRAWS)
    for i in range(BOOTSTRAP_DRAWS):
        draws[i] = a[rng.integers(0, a.size, a.size)].mean() / b[rng.integers(0, b.size, b.size)].mean()
    tail = 100.0 * (1.0 - LEVEL) / 2.0
    return (
        float(a.mean() / b.mean()),
        float(np.percentile(draws, tail)),
        float(np.percentile(draws, 100.0 - tail)),
    )


def ramadan_shape(
    load: pd.Series,
    *,
    ramadan: tuple[dt.date, dt.date],
    weekend: Sequence[int] = (5, 6),
    comparison_days: int = 28,
    night_hours: Sequence[int] = (0, 1, 2, 3),
    morning_hours: Sequence[int] = (8, 9, 10),
) -> Json:
    """How the daily shape of a metered load changes in Ramadan, against the weeks before and after.

    ``load`` is indexed by local time (hourly or finer; it is averaged to hours). Only complete
    working days count (``weekend`` is in Python weekday numbers). The weeks before are the
    ``comparison_days`` days that end the day before Ramadan; the weeks after start the day after
    ``ramadan[1]`` plus one (the Eid day itself is left out). Reports, with 95 % bootstrap intervals
    over days: the ratio of mean load in the night hours and in the morning hours, and the hour of
    the daily peak in each period. A counted peak hour is the mode over days.
    """
    hourly = load.resample("h").mean()
    days = _daily_matrix(hourly)
    stamps = pd.DatetimeIndex(days.index)
    working = ~np.isin(stamps.day_of_week, list(weekend))
    first, last = pd.Timestamp(ramadan[0]), pd.Timestamp(ramadan[1])
    before = (stamps >= first - pd.Timedelta(days=comparison_days)) & (stamps < first) & working
    during = (stamps >= first) & (stamps <= last) & working
    after = (
        (stamps > last + pd.Timedelta(days=1))
        & (stamps <= last + pd.Timedelta(days=1 + comparison_days))
        & working
    )
    matrix = days.to_numpy(dtype=float)
    periods = {"before": matrix[before], "ramadan": matrix[during], "after": matrix[after]}
    if min(len(v) for v in periods.values()) < 5:
        return {
            "ran": False,
            "reason": "fewer than 5 complete working days in a period",
            "days": {k: len(v) for k, v in periods.items()},
        }

    def hours_mean(block: FloatArray, hours: Sequence[int]) -> FloatArray:
        return np.asarray(block[:, list(hours)].mean(axis=1), dtype=float)

    def mode_hour(block: FloatArray) -> tuple[int, int]:
        peaks = block.argmax(axis=1)
        counts = np.bincount(peaks, minlength=24)
        return int(counts.argmax()), int(counts.max())

    out: Json = {"ran": True, "days": {k: len(v) for k, v in periods.items()}, "comparisons": {}}
    for other in ("before", "after"):
        night = _ratio_interval(
            hours_mean(periods["ramadan"], night_hours), hours_mean(periods[other], night_hours)
        )
        morning = _ratio_interval(
            hours_mean(periods["ramadan"], morning_hours), hours_mean(periods[other], morning_hours)
        )
        out["comparisons"][other] = {
            "night_ratio": [_round(v, 3) for v in night],
            "morning_ratio": [_round(v, 3) for v in morning],
        }
    out["peak_hour"] = {
        k: {"hour": mode_hour(v)[0], "days_at_that_hour": mode_hour(v)[1]} for k, v in periods.items()
    }
    out["profile"] = {k: [_round(float(x), 2) for x in v.mean(axis=0)] for k, v in periods.items()}
    out["ratios_are"] = "mean load in the period of Ramadan over mean load in the comparison period"
    return out


TETOUAN_FILE = Path("data") / "raw" / "D009_tetouan" / "tetouan_power_2017.csv"
TETOUAN_RAMADAN = (dt.date(2017, 5, 27), dt.date(2017, 6, 25))
"""Ramadan 1438 in Morocco: the Ministry of Habous and Islamic Affairs announced 27 May 2017 as the first
day (https://fr.le360.ma/societe/officiel-samedi-sera-le-1er-jour-du-ramadan-120669/) and 26 June as
Eid al-Fitr (https://www.bladi.net/date-aid-al-fitr-2017-maroc,48679.html), so the last day is 25 June.
Both are press reports of the ministry's announcements; the ministry's own page was not read."""
_ZONES = (1, 2, 3)
_COMPARISON_DAYS = 28


def _twin_assumptions(base: Path) -> Json:
    """What the two twins assume about Ramadan, read from their scenario files."""
    import yaml  # noqa: PLC0415

    scenarios = base / "src" / "barid" / "twin" / "scenarios"
    campus = yaml.safe_load((scenarios / "doha_campus.yaml").read_text(encoding="utf-8"))
    hotel = yaml.safe_load((scenarios / "doha_hotel.yaml").read_text(encoding="utf-8"))
    window = campus["schedules"]["teaching"]["ramadan"][0]
    occupancy = hotel["occupancy"]
    return {
        "campus_teaching_hours_in_ramadan": f"{window[0]} to {window[1]}",
        "campus_evening_or_night_load": "no evening or night load is encoded (equipment is off then)",
        "hotel_ramadan_occupancy_share": occupancy["ramadan"],
        "hotel_guest_out_in_morning_normal": occupancy["day_out"]["morning"],
        "hotel_guest_out_in_morning_ramadan": occupancy["day_out"]["ramadan_morning"],
        "source_files": [
            "src/barid/twin/scenarios/doha_campus.yaml",
            "src/barid/twin/scenarios/doha_hotel.yaml",
        ],
    }


def _read_tetouan(path: Path) -> pd.DataFrame:
    table = pd.read_csv(path)
    table.columns = pd.Index([" ".join(str(c).split()) for c in table.columns])
    table.index = pd.DatetimeIndex(pd.to_datetime(table["DateTime"], format="%m/%d/%Y %H:%M"))
    return table


def _tetouan_context(table: pd.DataFrame) -> Json:
    """Mean temperature and the last clock hour with daylight, in each of the three periods."""
    first, last = pd.Timestamp(TETOUAN_RAMADAN[0]), pd.Timestamp(TETOUAN_RAMADAN[1])
    spans = {
        "before": (first - pd.Timedelta(days=_COMPARISON_DAYS), first - pd.Timedelta(days=1)),
        "ramadan": (first, last),
        "after": (last + pd.Timedelta(days=2), last + pd.Timedelta(days=1 + _COMPARISON_DAYS)),
    }
    out: Json = {}
    for name, (lo, hi) in spans.items():
        block = table.loc[lo : hi + pd.Timedelta(hours=23, minutes=59)]
        light = block["general diffuse flows"].groupby(block.index.hour).mean()
        out[name] = {
            "mean_temperature_c": _round(float(block["Temperature"].mean()), 1),
            "last_hour_with_daylight": int(light.index[light > 5].max()),
        }
    return out


def _ramadan_reading(zones: Json, twin: Json) -> list[str]:
    """Plain sentences that set the meters next to the twins' assumptions; every figure is computed."""

    def span(key: str, other: str) -> str:
        values = [z["comparisons"][other][key][0] for z in zones.values()]
        return f"{min(values):.2f} to {max(values):.2f}"

    peaks = {z["peak_hour"][p]["hour"] for z in zones.values() for p in ("before", "ramadan", "after")}
    peak_text = f"hour {min(peaks)}" if len(peaks) == 1 else f"hours {min(peaks)} to {max(peaks)}"
    return [
        f"Morning (hours 8 to 10) load in Ramadan is {span('morning_ratio', 'before')} of the weeks "
        f"before and {span('morning_ratio', 'after')} of the weeks after, in the three zones: lower, "
        "but a dip, not a collapse. The campus twin's compressed day (first class "
        f"{twin['campus_teaching_hours_in_ramadan'].split(' to ')[0]}) points the same way for the morning; "
        "a city feeder cannot show whether a campus's 09:00 start and 14:00 end are right, so the "
        "meters neither support nor contradict those two times.",
        f"Night (hours 0 to 3) load is {span('night_ratio', 'before')} of the weeks before and "
        f"{span('night_ratio', 'after')} of the weeks after, and the daily peak stays at {peak_text} "
        "in every period (it moves by at most one hour). The shape moves toward the night and the "
        "evening plateau. The campus twin encodes no night or evening load in Ramadan; a city's night "
        "load is not a campus's, so that is neither supported nor contradicted here.",
        "The hotel twin's iftar function bookings and its evening and night guests point the same way "
        "as the night rise. Its Ramadan occupancy share "
        f"({twin['hotel_ramadan_occupancy_share']}) and morning absence "
        f"({twin['hotel_guest_out_in_morning_ramadan']} against {twin['hotel_guest_out_in_morning_normal']}) "
        "are not testable here: a feeder has no keys rented and no guests out.",
        "Nothing in these meters is a reason to change either simulator, and nothing here confirms them. "
        "What they carry is the direction and size of a city's Ramadan shape in one year in Morocco.",
    ]


def build_ramadan(root: Path | None = None) -> Json:
    """The Ramadan-shape report on the Tetouan meters (D009), or a statement that they are absent."""
    base = root or repo_root()
    head: Json = {
        "title": "Ramadan load shape on real meters",
        "reproduce": COMMAND,
        "dataset": {
            "id": "D009",
            "name": "Power consumption of Tetouan city (UCI Machine Learning Repository, id 849)",
            "licence": "CC BY 4.0",
            "citation": "Salam A., El Hibaoui A. (2018), IRSEC 2018; doi 10.24432/C5B034",
            "what": "ten-minute readings of three distribution zones of one Moroccan city, one year (2017)",
        },
        "ramadan_dates": {
            "first": TETOUAN_RAMADAN[0].isoformat(),
            "last": TETOUAN_RAMADAN[1].isoformat(),
            "source": "Morocco's Ministry of Habous and Islamic Affairs, as reported by the press",
            "urls": [
                "https://fr.le360.ma/societe/officiel-samedi-sera-le-1er-jour-du-ramadan-120669/",
                "https://www.bladi.net/date-aid-al-fitr-2017-maroc,48679.html",
            ],
        },
        "what_the_twins_assume": _twin_assumptions(base),
    }
    path = base / TETOUAN_FILE
    if not path.exists():
        return {**head, "ran": False, "reason": "D009 is not fetched here: run `barid data fetch D009`"}
    table = _read_tetouan(path)
    zones: Json = {}
    for zone in _ZONES:
        zones[f"zone {zone}"] = ramadan_shape(
            cast("pd.Series", table[f"Zone {zone} Power Consumption"]),
            ramadan=TETOUAN_RAMADAN,
            comparison_days=_COMPARISON_DAYS,
        )
    return {
        **head,
        "ran": True,
        "rows": len(table),
        "zones": zones,
        "context": _tetouan_context(table),
        "reading": _ramadan_reading(zones, head["what_the_twins_assume"]),
        "limits": [
            "one city network in Morocco, not a building in Doha: a campus's closed evenings and a "
            "hotel's guest rooms are not what a city feeder measures",
            "one year, one Ramadan: nothing here separates Ramadan from a cause specific to 2017",
            "season: Ramadan fell in late May and June, so the weeks before are spring and the weeks "
            "after are July; the temperature and daylight of each period are in `context`, and none of "
            "it is removed from the ratios",
            "twenty working days per period; intervals are over days, and days of one period are not "
            "independent draws of a year",
        ],
    }


_HOTEL = "reports/fdd/hotel_scenarios.json"


def build_fault_cost(root: Path | None = None) -> Json:
    """Error of the fault-cost screening estimate against the twin's simulated impact, per case."""
    base = root or repo_root()
    faults = json.loads((base / _HOTEL).read_text(encoding="utf-8"))["faults"]
    rows: list[Json] = []
    for f in faults:
        simulated, estimated = f.get("simulated_impact_kwh_th"), f.get("estimated_kwh_th")
        if simulated is None or estimated is None or simulated == 0:
            continue
        error = 100.0 * (estimated - simulated) / simulated
        rows.append(
            {
                "case": f["id"],
                "simulated_kwh_th": simulated,
                "estimated_kwh_th": estimated,
                "signed_error_pct": _round(error, 1),
                "absolute_error_pct": _round(abs(error), 1),
            }
        )
    signed = [r["signed_error_pct"] for r in rows]
    absolute = [r["absolute_error_pct"] for r in rows]
    total_sim = sum(r["simulated_kwh_th"] for r in rows)
    total_est = sum(r["estimated_kwh_th"] for r in rows)
    return {
        "title": "Fault-cost screening estimate: error against the twin's simulated impact",
        "reproduce": COMMAND,
        "simulated": True,
        "source": _HOTEL,
        "n": len(rows),
        "rows": rows,
        "overall": {
            "n": len(rows),
            "mean_signed_error_pct": _round(sum(signed) / len(signed), 1) if rows else None,
            "mean_absolute_error_pct": _round(sum(absolute) / len(absolute), 1) if rows else None,
            "pooled_signed_error_pct": _round(100.0 * (total_est - total_sim) / total_sim, 1)
            if rows
            else None,
        },
        "interval": "none: three cases are three cases, and the cases share one hotel",
        "not_covered": "the campus has no estimates; faults without their own chilled-water meter have none",
    }


def _fault_cost_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        "# Fault-cost screening estimate: error",
        "",
        f"Simulated data, `{report['source']}`. Error is (estimate - simulated impact) / simulated impact. "
        f"n = {report['n']}; interval: {report['interval']}.",
        "",
        "| case | simulated (kWh_th) | estimated (kWh_th) | signed error (%) | absolute error (%) |",
        "|---|---:|---:|---:|---:|",
    ]
    lines += [
        f"| {r['case']} | {r['simulated_kwh_th']:.1f} | {r['estimated_kwh_th']:.1f} | "
        f"{r['signed_error_pct']:.1f} | {r['absolute_error_pct']:.1f} |"
        for r in report["rows"]
    ]
    o = report["overall"]
    lines += [
        "",
        f"Overall (n = {o['n']}): mean signed {o['mean_signed_error_pct']:.1f} %, mean absolute "
        f"{o['mean_absolute_error_pct']:.1f} %, pooled signed {o['pooled_signed_error_pct']:.1f} %.",
        f"Not covered: {report['not_covered']}.",
        "",
    ]
    return "\n".join(lines)


# --- Markdown -----------------------------------------------------------------------------------


def _slices_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        "# Results by slice",
        "",
        f"Generated by `{report['reproduce']}` from the committed reports it names; nothing is refitted. "
        f"A slice with fewer than {report['small_slice_below']} units is marked **small**, not hidden. "
        "Units of one slice share a weather year or a site, so an interval describes the spread of the "
        "units, not the next building.",
        "",
    ]
    by_model: dict[str, list[Json]] = defaultdict(list)
    for row in report["rows"]:
        by_model[row["model"]].append(row)
    for model, rows in by_model.items():
        lines += [
            f"## {model}",
            "",
            "| data | cut | slice | n | metric | value | interval | |",
            "|---|---|---|---:|---|---:|---|---|",
        ]
        for r in rows:
            flag = "small" if r["small"] else ""
            lines.append(
                f"| {r['data_source']} | {r['kind']} | {r['slice']} | {r['n']} {r['unit']} | {r['metric']} | "
                f"{r['value']:.2f} | {r['low']:.2f} to {r['high']:.2f} ({r['interval']}) | {flag} |"
            )
        lines.append("")
    lines += ["## Cuts the committed reports do not hold", "", "| model | cut | reason |", "|---|---|---|"]
    lines += [f"| {g['model']} | {g['kind']} | {g['reason']} |" for g in report["gaps"]]
    return "\n".join(lines) + "\n"


def _leakage_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        "# Leakage checks on the committed reports",
        "",
        f"Generated by `{report['reproduce']}`. Placebo units are simulated. The code-level guards "
        f"are in {report['code_level_guards']}.",
        "",
        "| check | model | claim | result | evidence |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {c['id']} | {c['model']} | {c['claim']} | {'pass' if c['passed'] else 'FAIL'} | {c['evidence']} |"
        for c in report["checks"]
    ]
    lines += [
        "",
        "## The fix's own weather pair",
        "",
        "The twins' placebo units cover nine weather-year pairs, and the pair of each campus fix (2024 then "
        "2025 for I1) is one of them. A fix's interval is calibrated without that pair's units. The table "
        "gives the stored interval, the same interval computed with and without the pair, and the truth.",
        "",
        "| fix | weather pair | units | in the pair | used by the stored interval | stored (kWh) "
        "| with the pair (kWh) | without the pair (kWh) | true (kWh) |",
        "|---|---|---:|---:|---:|---|---|---|---:|",
    ]
    for s in report["own_pair_sensitivity"]:
        lines.append(
            f"| {s['intervention']} | {s['weather_pair_of_the_fix']} | {s['units_in_calibration']} | "
            f"{s['units_in_the_fix_pair']} | {s['units_the_stored_interval_used']} | "
            f"{s['stored_interval_kwh']} | {s['interval_kwh']} | {s['interval_without_own_pair_kwh']} | "
            f"{s['true_saved_kwh']} |"
        )
    return "\n".join(lines) + "\n"


def _fmt(v: Sequence[float]) -> str:
    return f"{v[0]:.2f} ({v[1]:.2f} to {v[2]:.2f})"


def _ramadan_markdown(report: Mapping[str, Any]) -> str:
    ds, dates, twin = report["dataset"], report["ramadan_dates"], report["what_the_twins_assume"]
    lines = [
        "# Ramadan load shape on real meters",
        "",
        f"Dataset {ds['id']}: {ds['name']}, licence {ds['licence']}. Citation: {ds['citation']}. "
        f"Ramadan {dates['first']} to {dates['last']} ({dates['source']}; {', '.join(dates['urls'])}).",
        "",
    ]
    if not report["ran"]:
        return "\n".join([*lines, f"**Not run.** {report['reason']}.", ""])
    lines += [
        "Ratios are mean load in Ramadan over mean load in the comparison weeks, working days only "
        "(Monday to Friday), with 95 % bootstrap intervals over days. Night is hours 0 to 3, morning "
        "is hours 8 to 10, in the dataset's clock.",
        "",
        "| zone | days (before, Ramadan, after) | night vs before | night vs after | morning vs before "
        "| morning vs after | peak hour before, Ramadan, after |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, z in report["zones"].items():
        c, p, d = z["comparisons"], z["peak_hour"], z["days"]
        lines.append(
            f"| {name} | {d['before']}, {d['ramadan']}, {d['after']} | {_fmt(c['before']['night_ratio'])} "
            f"| {_fmt(c['after']['night_ratio'])} | {_fmt(c['before']['morning_ratio'])} "
            f"| {_fmt(c['after']['morning_ratio'])} | {p['before']['hour']}, {p['ramadan']['hour']}, "
            f"{p['after']['hour']} |"
        )
    lines += [
        "",
        "## Context of the three periods",
        "",
        "| period | mean temperature (C) | last hour with daylight |",
        "|---|---:|---:|",
    ]
    lines += [
        f"| {k} | {v['mean_temperature_c']} | {v['last_hour_with_daylight']} |"
        for k, v in report["context"].items()
    ]
    lines += [
        "",
        "## Next to the twins",
        "",
        f"- Campus twin: teaching hours in Ramadan are {twin['campus_teaching_hours_in_ramadan']}, and "
        f"{twin['campus_evening_or_night_load']}.",
        f"- Hotel twin: Ramadan occupancy share {twin['hotel_ramadan_occupancy_share']}; the share of "
        f"staying guests out in the morning drops from {twin['hotel_guest_out_in_morning_normal']} to "
        f"{twin['hotel_guest_out_in_morning_ramadan']}; iftar function bookings are added.",
        "",
        *[f"- {x}" for x in report["reading"]],
        "",
        "## Limits",
        "",
        *[f"- {x}" for x in report["limits"]],
        "",
    ]
    return "\n".join(lines)


# --- Writing --------------------------------------------------------------------------------------


def write_reports(root: Path | None = None) -> list[Path]:
    """Write the three reports under ``reports/ml/`` and return their paths."""
    base = root or repo_root()
    out = base / OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, payload, render in (
        ("slices", build_slices(base), _slices_markdown),
        ("leakage", build_leakage(base), _leakage_markdown),
        ("ramadan", build_ramadan(base), _ramadan_markdown),
        ("fault_cost", build_fault_cost(base), _fault_cost_markdown),
    ):
        json_path = out / f"{name}.json"
        json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        md_path = out / f"{name}.md"
        md_path.write_text(render(payload), encoding="utf-8")
        written += [json_path, md_path]
    return written


def main(argv: Sequence[str] | None = None) -> int:
    del argv
    for path in write_reports():
        sys.stdout.write(f"{path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
