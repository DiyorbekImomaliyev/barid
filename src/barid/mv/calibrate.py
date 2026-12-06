"""Placebo-calibrated savings intervals, proved on real chilled-water meters (BDG2).

Guideline 14's fractional savings uncertainty (FSU) describes a baseline's scatter in the year
it was fitted. A saving is read in a later year, and buildings shift between years (weather,
use, operation), so FSU is blind to the error that matters most. The interval here is
calibrated instead on *placebo units*: a meter and a pair of years with no known
intervention, fitted on the first year and predicting the second exactly as a subject is.
With no intervention the true saving is zero, so each unit's signed cumulative error::

    e = (sum predicted - sum metered) / sum predicted

is the error of a whole saving, year shift included. Split conformal prediction on those
errors (Angelopoulos and Bates, 2021, arXiv:2107.07511) turns a subject's estimated saving
fraction ``f`` over a predicted baseline ``P`` into the interval::

    [(f - q_hi) * P, (f - q_lo) * P],  q_lo = e_(floor((n+1) a/2)),  q_hi = e_(ceil((n+1)(1 - a/2)))

where ``e_(k)`` is the k-th smallest of ``n`` placebo errors and ``a`` is one minus the level.
It covers the true saving with probability at least ``1 - a`` when the subject's error is
exchangeable with the placebo errors. It may be asymmetric, which is right when baselines
lean one way. A 90 % interval needs ``n >= 19``.

The proof uses real meters: the 213 Building Data Genome 2 chilled-water meters at the three
hot sites (Fox, Bull, Panther), frozen in ``barid/data/manifests/bdg2_calibration_meters.csv``.
Each is fitted on 2016 by the production estimator (:func:`barid.mv.savings.verify_savings`:
TOWT with the site's own weather) and predicts all of 2017. Meters at one site share one
weather year, so exchangeability is tested leave-one-site-out: calibrate on two sites and
count how often the interval covers the zero saving of each meter at the third.

The recovery test injects a known saving into 2017 and runs the same estimator again. For
this estimator the error does not depend on the injected saving (estimate minus known saving
equals the placebo estimate), so the test checks sign, window and units, and draws a power
curve. It is never extra evidence of coverage.
"""

from __future__ import annotations

import csv
import io
import json
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, fields
from fractions import Fraction
from importlib import resources
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd
from scipy import stats

from barid.data.bdg2 import PROVENANCE, TEST_YEAR, TRAIN_YEAR, Bdg2, require_zenodo
from barid.mv.bdg2_quality import HOT_SITES
from barid.mv.outcome import baseline_meets_g14
from barid.mv.plan import BUILDING, UNIT
from barid.mv.savings import SavingsResult, verify_savings
from barid.paths import repo_root
from barid.stats.metrics import HOURLY, FitMetrics, fit_metrics

__all__ = [
    "ALPHA",
    "EVERY_HOUR",
    "PLACEBO_REPORT",
    "PLACEBO_UNITS",
    "SHARES",
    "Bounds",
    "CalibratedInterval",
    "GroupCoverage",
    "Injection",
    "LeakageError",
    "PlaceboUnit",
    "PowerPoint",
    "RecoveryCase",
    "TwinScore",
    "calibrated_interval",
    "calibration_meters",
    "check_time_order",
    "conformal_bounds",
    "exact_interval",
    "hotel_answer",
    "leave_one_group_out",
    "markdown",
    "meters_csv",
    "min_units",
    "placebo_unit",
    "placebo_units",
    "power_curve",
    "read_twin_scores",
    "read_twin_summary",
    "real_meter_bounds",
    "recovery",
    "run",
    "select_meters",
    "share_for_power",
    "smallest_verified_share",
    "split_years",
    "summarise",
    "twin_bounds",
    "twin_evidence",
    "twin_markdown",
    "twin_scores_csv",
    "twin_summary",
    "verified_threshold",
    "within_target",
    "write_reports",
    "write_twin_reports",
]

FloatArray = npt.NDArray[np.float64]

ALPHA = 0.10
"""One minus the interval's level: the headline interval is 90 %."""
TARGET_PCT, TOLERANCE_PCT = 90, 5
"""Empirical coverage on every held-out site must be 90 % +/- 5 %."""
SHARES = (0.02, 0.05, 0.10, 0.20)
"""Savings injected by the recovery test, as shares of the metered reporting-year cooling."""
POWER_PCT = 80
"""A share counts as provable when at least this share of meters read "verified" (80 % power)."""
CONFIDENCE = 0.95
"""Level of the binomial interval reported beside each coverage figure."""
DRIFT_TOLERANCE = 1e-9
"""Recovery code check: largest drift allowed, as a share of the predicted baseline (float noise)."""

MANIFEST = "bdg2_calibration_meters.csv"
REPORT_DIR = repo_root() / "reports" / "mv" / "calibration"
REPORT_JSON = "bdg2_calibration.json"
REPORT_MD = "bdg2_calibration.md"
REPORT_CSV = "bdg2_calibration_meters.csv"
COMMAND = "uv run barid mv calibrate"


# --- Split conformal on placebo errors -------------------------------------------------------


def _ranks(n: int, alpha: float) -> tuple[int, int]:
    """1-based ranks of the lower and upper quantile; exact arithmetic, so 20 * 0.05 is 1."""
    a = Fraction(alpha).limit_denominator(10**6)
    return math.floor((n + 1) * a / 2), math.ceil((n + 1) * (1 - a / 2))


def min_units(alpha: float = ALPHA) -> int:
    """Fewest placebo units that give a finite two-sided interval (19 at 90 %)."""
    return math.ceil(2 / Fraction(alpha).limit_denominator(10**6)) - 1


@dataclass(frozen=True, slots=True)
class Bounds:
    """Quantiles of the placebo errors: a new error lies in ``[low, high]`` with probability >= level."""

    low: float
    high: float
    units: int
    alpha: float = ALPHA

    @property
    def level(self) -> float:
        return 1.0 - self.alpha

    def covers(self, error: float) -> bool:
        return self.low <= error <= self.high


def conformal_bounds(errors: npt.ArrayLike, alpha: float = ALPHA) -> Bounds | None:
    """Split-conformal quantiles of placebo errors; ``None`` when there are too few units."""
    e = np.sort(np.asarray(errors, dtype=float).ravel())
    if not np.isfinite(e).all():
        msg = "placebo errors must be finite"
        raise ValueError(msg)
    low, high = _ranks(e.size, alpha)
    if low < 1 or high > e.size:
        return None
    return Bounds(low=float(e[low - 1]), high=float(e[high - 1]), units=int(e.size), alpha=alpha)


@dataclass(frozen=True, slots=True)
class CalibratedInterval:
    """A saving with its placebo-calibrated interval, in kWh."""

    saved_kwh: float
    low_kwh: float
    high_kwh: float
    level: float
    units: int

    def contains(self, kwh: float) -> bool:
        return self.low_kwh <= kwh <= self.high_kwh

    @property
    def shows_saving(self) -> bool:
        """The whole interval is above zero: the first half of the "verified" rule."""
        return self.low_kwh > 0


def calibrated_interval(saved_kwh: float, baseline_kwh: float, bounds: Bounds) -> CalibratedInterval:
    """``[(f - q_hi) P, (f - q_lo) P]`` with ``f = saved / P``, written as ``saved - q P``."""
    if not baseline_kwh > 0:
        msg = f"the predicted baseline must be positive, got {baseline_kwh}"
        raise ValueError(msg)
    return CalibratedInterval(
        saved_kwh=saved_kwh,
        low_kwh=saved_kwh - bounds.high * baseline_kwh,
        high_kwh=saved_kwh - bounds.low * baseline_kwh,
        level=bounds.level,
        units=bounds.units,
    )


# --- Coverage, leaving one group out ----------------------------------------------------------


def within_target(covered: int, units: int) -> bool:
    """Coverage within 90 % +/- 5 %, in integers so 85 % is inside and 84.9 % is not."""
    return (TARGET_PCT - TOLERANCE_PCT) * units <= 100 * covered <= (TARGET_PCT + TOLERANCE_PCT) * units


def exact_interval(covered: int, units: int, confidence: float = CONFIDENCE) -> tuple[float, float]:
    """Clopper-Pearson interval of a coverage share, as if the units were independent."""
    tail = (1.0 - confidence) / 2.0
    low = 0.0 if covered == 0 else float(stats.beta.ppf(tail, covered, units - covered + 1))
    high = 1.0 if covered == units else float(stats.beta.ppf(1.0 - tail, covered + 1, units - covered))
    return low, high


@dataclass(frozen=True, slots=True)
class GroupCoverage:
    """How often the interval calibrated without a group covers the zero saving of its units."""

    group: str
    units: int
    covered: int
    bounds: Bounds
    """Calibrated on every unit outside the group."""

    @property
    def coverage(self) -> float:
        return self.covered / self.units

    @property
    def within_target(self) -> bool:
        return within_target(self.covered, self.units)


def leave_one_group_out(
    groups: Sequence[str], errors: Sequence[float], alpha: float = ALPHA
) -> list[GroupCoverage]:
    """Hold out each group in turn; calibrate on the rest and count the held-out units covered.

    The held-out group's errors never enter its own calibration; a group whose complement has
    fewer than :func:`min_units` units cannot be validated, which is an error, not a pass.
    """
    names = np.asarray(groups, dtype=str)
    e = np.asarray(errors, dtype=float)
    if names.shape != e.shape:
        msg = "one group per error"
        raise ValueError(msg)
    result: list[GroupCoverage] = []
    for group in sorted(set(groups)):
        held = names == group
        bounds = conformal_bounds(e[~held], alpha)
        if bounds is None:
            msg = f"too few calibration units outside {group!r} ({int((~held).sum())} < {min_units(alpha)})"
            raise ValueError(msg)
        covered = sum(bounds.covers(float(x)) for x in e[held])
        result.append(GroupCoverage(group=group, units=int(held.sum()), covered=covered, bounds=bounds))
    return result


# --- Placebo units on BDG2 --------------------------------------------------------------------


class LeakageError(Exception):
    """A baseline would be fitted on, or after, the period it is scored on."""


def check_time_order(fit: pd.DatetimeIndex, scored: pd.DatetimeIndex) -> None:
    """Every fit timestamp must be earlier than every scored timestamp."""
    if not (len(fit) and len(scored)):
        return
    last_fit, first_scored = fit.to_numpy().max(), scored.to_numpy().min()
    if bool(last_fit >= first_scored):
        msg = f"fit data reach {last_fit}, but scoring starts at {first_scored}"
        raise LeakageError(msg)


def split_years(
    frame: pd.DataFrame, fit_year: int = TRAIN_YEAR, test_year: int = TEST_YEAR
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The baseline year and the reporting year of one meter, checked for time order."""
    years = pd.DatetimeIndex(frame.index).year
    baseline, reporting = frame.loc[years == fit_year], frame.loc[years == test_year]
    check_time_order(pd.DatetimeIndex(baseline.index), pd.DatetimeIndex(reporting.index))
    return baseline, reporting


@dataclass(frozen=True, slots=True)
class Injection:
    """The estimator's saving after a known share of the metered reporting-year cooling is removed."""

    share: float
    known_kwh: float
    saved_kwh: float
    baseline_kwh: float


@dataclass(frozen=True, slots=True)
class PlaceboUnit:
    """One meter fitted on one year and scored on the next, with no known intervention."""

    meter: str
    site: str
    placebo: SavingsResult
    test: FitMetrics
    """Guideline 14 metrics of the forecast on the reporting year (``p = 0``)."""
    injections: tuple[Injection, ...] = ()

    @property
    def error(self) -> float:
        """Signed cumulative error as a fraction of the predicted baseline; the true value is zero."""
        return self.placebo.saved_kwh / self.placebo.baseline_kwh

    @property
    def meets_g14_baseline(self) -> bool:
        """The baseline-fitness test the verdict uses: in-sample on 2016, ``n - p``."""
        return baseline_meets_g14(self.placebo)

    @property
    def meets_g14_test(self) -> bool:
        """The forecast still meets the hourly limits on 2017, ``p = 0``."""
        return self.test.meets(HOURLY)


def placebo_unit(
    meter: str, site: str, frame: pd.DataFrame, *, shares: Sequence[float] = SHARES, alpha: float = ALPHA
) -> PlaceboUnit:
    """Fit on the first year, predict the second, and repeat with each share removed from it.

    ``frame`` is hourly with ``temperature_c`` and ``load_kwh``. The known saving of a share is
    that share of the metered energy in the hours the estimate covers (both a prediction and a
    reading), so the estimate and the truth have the same window.
    """
    baseline, reporting = split_years(frame)
    placebo, model = verify_savings(baseline, reporting, confidence=1.0 - alpha)
    predicted = model.predict_frame(reporting)
    metered = reporting["load_kwh"].to_numpy(dtype=float)
    measured_kwh = float(metered[np.isfinite(predicted) & np.isfinite(metered)].sum())
    injections: list[Injection] = []
    for share in shares:
        injected = reporting.assign(load_kwh=reporting["load_kwh"] * (1.0 - share))
        result, _ = verify_savings(baseline, injected, confidence=1.0 - alpha, model=model)
        injections.append(
            Injection(
                share=share,
                known_kwh=share * measured_kwh,
                saved_kwh=result.saved_kwh,
                baseline_kwh=result.baseline_kwh,
            )
        )
    return PlaceboUnit(
        meter=meter,
        site=site,
        placebo=placebo,
        test=fit_metrics(metered, predicted, n_params=0),
        injections=tuple(injections),
    )


def select_meters(data: Bdg2) -> list[tuple[str, str]]:
    """The rule the manifest froze: usable chilled-water meters at the hot sites, by name."""
    pairs = [(meter, meter.split("_", 1)[0]) for meter in data.usable_meters()]
    return sorted((meter, site) for meter, site in pairs if site in HOT_SITES)


def calibration_meters() -> list[tuple[str, str]]:
    """The frozen calibration set: ``(meter, site)`` pairs from the committed manifest."""
    text = resources.files("barid.data").joinpath("manifests", MANIFEST).read_text(encoding="utf-8")
    return [(row["meter"], row["site"]) for row in csv.DictReader(io.StringIO(text))]


def placebo_units(
    data: Bdg2, meters: Sequence[tuple[str, str]], *, shares: Sequence[float] = SHARES, alpha: float = ALPHA
) -> list[PlaceboUnit]:
    """Placebo units for the given meters. A meter TOWT cannot fit is left out, not hidden:
    the report states fitted against considered."""
    weather = {site: data.site_weather(site)["temperature_c"] for site in sorted({s for _, s in meters})}
    units: list[PlaceboUnit] = []
    for meter, site in meters:
        frame = pd.DataFrame({"temperature_c": weather[site], "load_kwh": data.chilled_water[meter]})
        try:
            units.append(placebo_unit(meter, site, frame, shares=shares, alpha=alpha))
        except ValueError:
            continue
    return units


# --- Recovery test: code check and power curve ------------------------------------------------


@dataclass(frozen=True, slots=True)
class RecoveryCase:
    meter: str
    share: float
    known_kwh: float
    baseline_kwh: float
    interval: CalibratedInterval
    verified: bool
    """The product's rule: the calibrated interval is above zero and the baseline meets G14."""
    drift_kwh: float
    """(estimate - known saving) - placebo estimate: zero when sign, window and units are right."""

    @property
    def drift_ok(self) -> bool:
        return abs(self.drift_kwh) <= DRIFT_TOLERANCE * self.baseline_kwh


def recovery(units: Iterable[PlaceboUnit], bounds: Mapping[str, Bounds]) -> list[RecoveryCase]:
    """Injected savings on the meters that meet Guideline 14 on the reporting year.

    ``bounds`` maps each site to the quantiles calibrated without it, so no meter's own
    error enters its interval.
    """
    cases: list[RecoveryCase] = []
    for unit in units:
        if not unit.meets_g14_test:
            continue
        for injection in unit.injections:
            interval = calibrated_interval(injection.saved_kwh, injection.baseline_kwh, bounds[unit.site])
            cases.append(
                RecoveryCase(
                    meter=unit.meter,
                    share=injection.share,
                    known_kwh=injection.known_kwh,
                    baseline_kwh=injection.baseline_kwh,
                    interval=interval,
                    verified=interval.shows_saving and unit.meets_g14_baseline,
                    drift_kwh=injection.saved_kwh - injection.known_kwh - unit.placebo.saved_kwh,
                )
            )
    return cases


@dataclass(frozen=True, slots=True)
class PowerPoint:
    share: float
    cases: int
    verified: int
    known_inside: int
    """Cases whose known saving lies in the interval: the placebo coverage again, by construction."""


def power_curve(cases: Sequence[RecoveryCase]) -> list[PowerPoint]:
    points: list[PowerPoint] = []
    for share in sorted({c.share for c in cases}):
        group = [c for c in cases if c.share == share]
        points.append(
            PowerPoint(
                share=share,
                cases=len(group),
                verified=sum(c.verified for c in group),
                known_inside=sum(c.interval.contains(c.known_kwh) for c in group),
            )
        )
    return points


def smallest_verified_share(curve: Sequence[PowerPoint], power_pct: int = POWER_PCT) -> float | None:
    """The smallest injected share that at least ``power_pct`` % of meters read as verified."""
    for point in sorted(curve, key=lambda p: p.share):
        if point.cases and 100 * point.verified >= power_pct * point.cases:
            return point.share
    return None


def verified_threshold(unit: PlaceboUnit, bounds: Bounds) -> float | None:
    """The injected share above which this meter reads as verified; ``None`` when it never can.

    The estimate is linear in the injected share (the code check proves it), so the interval's
    lower end, ``saved + s * metered - q_hi * P``, clears zero once ``s`` exceeds
    ``(q_hi * P - saved) / metered``. A baseline that fails Guideline 14 is never verified.
    """
    if not unit.meets_g14_baseline:
        return None
    p = unit.placebo
    return max(0.0, (bounds.high * p.baseline_kwh - p.saved_kwh) / p.actual_kwh)


def share_for_power(thresholds: Sequence[float], power_pct: int) -> float | None:
    """The smallest share that at least ``power_pct`` % of these meters read as verified."""
    if not thresholds:
        return None
    rank = math.ceil(power_pct * len(thresholds) / 100)
    return sorted(thresholds)[rank - 1]


# --- Report -----------------------------------------------------------------------------------


def _pct(value: float, digits: int = 2) -> float:
    return round(100.0 * value, digits)


def _coverage(covered: int, units: int) -> dict[str, Any]:
    low, high = exact_interval(covered, units)
    return {
        "units": units,
        "covered": covered,
        "coverage_pct": _pct(covered / units),
        "binomial_95_pct": [_pct(low), _pct(high)],
        "within_target": within_target(covered, units),
    }


def _bounds(bounds: Bounds) -> dict[str, Any]:
    return {
        "q_lo_pct": _pct(bounds.low, 3),
        "q_hi_pct": _pct(bounds.high, 3),
        "calibration_units": bounds.units,
    }


def _fit_counts(units: Sequence[PlaceboUnit]) -> dict[str, int]:
    return {
        "meters": len(units),
        "meets_g14_2016": sum(u.meets_g14_baseline for u in units),
        "meets_g14_2017": sum(u.meets_g14_test for u in units),
    }


def _fsu_covers(unit: PlaceboUnit) -> bool:
    return unit.placebo.ci_low <= 0.0 <= unit.placebo.ci_high


def _share_pct(share: float | None) -> float | None:
    return None if share is None else _pct(share, 1)


def _recovery_section(units: Sequence[PlaceboUnit], bounds: Mapping[str, Bounds]) -> dict[str, Any]:
    passing = [u for u in units if u.meets_g14_test]
    cases = recovery(passing, bounds)
    curve = power_curve(cases)
    placebo_covered = sum(bounds[u.site].covers(u.error) for u in passing)
    return {
        "label": "code check and power curve, not coverage: for this estimator the error does not depend "
        "on the injected saving",
        "meters": len(passing),
        "meters_meeting_g14_2016": sum(u.meets_g14_baseline for u in passing),
        "verified_rule": "the calibrated interval is above zero and the 2016 baseline meets Guideline 14",
        "code_check": {
            "cases": len(cases),
            "tolerance_share_of_baseline": DRIFT_TOLERANCE,
            "passed": all(c.drift_ok for c in cases),
        },
        "placebo_covered": placebo_covered,
        "known_inside_equals_placebo_covered": all(p.known_inside == placebo_covered for p in curve),
        "power": [
            {
                "share_pct": _pct(p.share, 1),
                "cases": p.cases,
                "verified": p.verified,
                "verified_pct": _pct(p.verified / p.cases, 1),
                "known_inside": p.known_inside,
            }
            for p in curve
        ],
        "power_target_pct": POWER_PCT,
        "smallest_verified_share_pct": _share_pct(smallest_verified_share(curve)),
        "per_meter": _thresholds(passing, bounds),
    }


def _thresholds(units: Sequence[PlaceboUnit], bounds: Mapping[str, Bounds]) -> dict[str, Any]:
    """Where each meter would first read verified, between and beyond the injected shares."""
    found = [verified_threshold(u, bounds[u.site]) for u in units]
    able = [t for t in found if t is not None]
    return {
        "meters_that_can_be_verified": len(able),
        "median_share_pct": _share_pct(share_for_power(able, 50)),
        "share_for_power_pct": _share_pct(share_for_power(able, POWER_PCT)),
    }


def _coverage_section(units: Sequence[PlaceboUnit], alpha: float) -> tuple[dict[str, Any], dict[str, Bounds]]:
    """Leave-one-site-out coverage, pooled coverage, and the bounds calibrated on every unit."""
    loso = leave_one_group_out([u.site for u in units], [u.error for u in units], alpha)
    everyone = conformal_bounds([u.error for u in units], alpha)
    if everyone is None:
        msg = f"too few placebo units ({len(units)} < {min_units(alpha)})"
        raise ValueError(msg)
    section = {
        "by_site": {c.group: {**_coverage(c.covered, c.units), **_bounds(c.bounds)} for c in loso},
        "pooled": _coverage(sum(c.covered for c in loso), sum(c.units for c in loso)),
        "all_units": _bounds(everyone),
    }
    return section, {c.group: c.bounds for c in loso}


def summarise(units: Sequence[PlaceboUnit], considered: int, alpha: float = ALPHA) -> dict[str, Any]:
    """Every figure of the calibration report, computed from the placebo units."""
    coverage, bounds = _coverage_section(units, alpha)
    sensitivity, _ = _coverage_section([u for u in units if u.meets_g14_baseline], alpha)
    sites = sorted({u.site for u in units})
    return {
        "title": "Savings interval calibrated on real chilled-water meters (BDG2)",
        "reproduce": COMMAND,
        "data": {"source": PROVENANCE.source, "licence": PROVENANCE.licence, "simulated": False},
        "energy_unit": "kWh, as BDG2 labels these chilled-water meters",
        "estimator": (
            f"barid.mv.savings.verify_savings: TOWT (LBNL) fitted on {TRAIN_YEAR} with the site's own "
            f"weather, predicting every hour of {TEST_YEAR}; the reporting window is the whole year"
        ),
        "selection": {
            "rule": "BDG2 cleaned chilled-water meters at Fox, Bull and Panther with at most 20 % missing "
            "hours and a positive 2016 mean",
            "manifest": f"src/barid/data/manifests/{MANIFEST}",
            "considered": considered,
            "fitted": len(units),
        },
        "level_pct": _pct(1.0 - alpha, 1),
        "target": {"coverage_pct": TARGET_PCT, "tolerance_pct": TOLERANCE_PCT},
        "fit": {
            "all": _fit_counts(units),
            "by_site": {s: _fit_counts([u for u in units if u.site == s]) for s in sites},
        },
        "coverage": {
            "method": "leave one site out: calibrate on the other sites' placebo errors; a held-out meter "
            "is covered when its interval contains its true saving, zero",
            **coverage,
            "g14_fsu": _coverage(sum(_fsu_covers(u) for u in units), len(units)),
        },
        "sensitivity": {
            "label": "not the headline, and chosen after the headline was known: calibration and "
            "held-out meters are restricted to baselines that meet Guideline 14 on 2016, the only ones a "
            "verdict can use",
            **sensitivity,
        },
        "recovery": _recovery_section(units, bounds),
    }


def _fit_row(name: str, counts: Mapping[str, int]) -> str:
    n = counts["meters"]
    return (
        f"| {name} | {n} | {counts['meets_g14_2016']} ({_pct(counts['meets_g14_2016'] / n, 1)} %) "
        f"| {counts['meets_g14_2017']} ({_pct(counts['meets_g14_2017'] / n, 1)} %) |"
    )


def _verdict(row: Mapping[str, Any], target: Mapping[str, int]) -> str:
    """Within the band, or which side of it: above is conservative, below is too narrow."""
    if row["within_target"]:
        return "within"
    return "above" if row["coverage_pct"] > target["coverage_pct"] else "below"


def _coverage_table(section: Mapping[str, Any], target: Mapping[str, int]) -> list[str]:
    def line(name: str, row: Mapping[str, Any]) -> str:
        low, high = row["binomial_95_pct"]
        q = (
            f"{row['calibration_units']} | {row['q_lo_pct']:.1f} % | {row['q_hi_pct']:.1f} %"
            if "q_lo_pct" in row
            else " | | "
        )
        return (
            f"| {name} | {row['units']} | {q} | {row['covered']} | **{row['coverage_pct']:.1f} %** "
            f"| {low:.1f} to {high:.1f} % | {_verdict(row, target)} |"
        )

    rows = [line(site, row) for site, row in section["by_site"].items()]
    rows.append(line("**Pooled**", section["pooled"]))
    if "g14_fsu" in section:
        rows.append(line("G14 FSU, same meters", section["g14_fsu"]))
    return [
        "| Held-out site | Meters | Calibration units | q_lo | q_hi | Covered | Coverage | 95 % binomial "
        f"| Against {target['coverage_pct']} % ± {target['tolerance_pct']} % |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|",
        *rows,
    ]


def _headline(summary: Mapping[str, Any]) -> list[str]:
    cov, target, level = summary["coverage"], summary["target"], summary["level_pct"]
    pooled, by_site = cov["pooled"], cov["by_site"]
    goal = f"{target['coverage_pct']} % ± {target['tolerance_pct']} %"
    sides = {
        side: [s for s, row in by_site.items() if _verdict(row, target) == side]
        for side in ("below", "above")
    }
    sites = ", ".join(f"{site} {row['coverage_pct']:.1f} %" for site, row in by_site.items())
    notes = [f"{', '.join(sites_)} {side} the band" for side, sites_ in sides.items() if sites_]
    return [
        f"**Leave-one-site-out coverage of the {level:g} % calibrated interval: "
        f"{pooled['coverage_pct']:.1f} % pooled over {pooled['units']} real meters, which "
        f"{'meets' if pooled['within_target'] else 'misses'} the target of {goal}.** "
        f"By held-out site: {sites}"
        + (f" ({'; '.join(notes)})." if notes else ", every site within the band."),
        "",
        f"On the same placebo units, the Guideline 14 FSU {level:g} % interval (in-year scatter only) covers "
        f"the zero saving for {cov['g14_fsu']['coverage_pct']:.1f} % of meters.",
    ]


def _recovery_lines(rec: Mapping[str, Any]) -> list[str]:
    check, smallest, each = rec["code_check"], rec["smallest_verified_share_pct"], rec["per_meter"]
    shares = ", ".join(f"{p['share_pct']:g}" for p in rec["power"])
    every = "every" if rec["known_inside_equals_placebo_covered"] else "not every"
    found = f"**{smallest:g} %**" if smallest is not None else "**none of the tested shares**"
    return [
        "## Recovery test: a code check and a power curve, not coverage",
        "",
        f"{rec['meters']} meters meet Guideline 14 on 2017. Into each, a known saving of {shares} % of its "
        "metered 2017 cooling is injected and the same estimator runs again, with each meter's interval "
        f"calibrated without its own site. {rec['meters_meeting_g14_2016']} of these {rec['meters']} "
        "baselines also meet Guideline 14 on 2016, which the verdict needs.",
        "",
        f"- **Code check: {'passed' if check['passed'] else 'FAILED'}.** On all {check['cases']} cases the "
        "estimate minus the known saving equals the placebo estimate, to within "
        f"{check['tolerance_share_of_baseline']:g} of the predicted baseline: sign, window and units are "
        "right.",
        f"- The known saving lies inside its interval for {rec['placebo_covered']} of {rec['meters']} meters "
        f"at {every} share: exactly the meters whose placebo error the interval covers. The error does not "
        "depend on the injected saving, so this is no extra evidence of coverage.",
        "",
        "| Injected saving | Meters | Verified | Known saving inside its interval |",
        "|---:|---:|---:|---:|",
        *(
            f"| {p['share_pct']:g} % | {p['cases']} | {p['verified']} ({p['verified_pct']:g} %) "
            f"| {p['known_inside']} |"
            for p in rec["power"]
        ),
        "",
        f"Smallest injected saving that at least {rec['power_target_pct']} % of these meters read as "
        f"verified: {found}. Verified means {rec['verified_rule']}.",
        "",
        f"Beyond the tested shares: {each['meters_that_can_be_verified']} of the {rec['meters']} meters can "
        "be verified at all, and the share each needs follows from the code check (the estimate is "
        f"linear in the injected saving). Half of them read verified from {_share(each['median_share_pct'])} "
        f"and {rec['power_target_pct']} % of them from {_share(each['share_for_power_pct'])} of their "
        "metered cooling.",
    ]


def _share(pct: float | None) -> str:
    return "no share" if pct is None else f"{pct:g} %"


def markdown(summary: Mapping[str, Any]) -> str:
    """The report a person reads; every figure comes from :func:`summarise`."""
    sel, fit, cov = summary["selection"], summary["fit"], summary["coverage"]
    everyone, target, sens = cov["all_units"], summary["target"], summary["sensitivity"]
    lines = [
        f"# {summary['title']}",
        "",
        f"Generated by `{summary['reproduce']}`. Real metered buildings: {sel['fitted']} of "
        f"{sel['considered']} chilled-water meters fitted. Data: {summary['data']['source']} Licence: "
        f"{summary['data']['licence']}. Energy in {summary['energy_unit']}.",
        "",
        *_headline(summary),
        "",
        "## Fit",
        "",
        f"Estimator: {summary['estimator']}. Selection: {sel['rule']}, frozen in `{sel['manifest']}`. "
        "Which meters pass, with their statistics: `bdg2_calibration_meters.csv`.",
        "",
        "| Site | Meters | Meets G14 on 2016 (fit, n - p) | Meets G14 on 2017 (forecast, p = 0) |",
        "|---|---:|---:|---:|",
        *(_fit_row(site, counts) for site, counts in fit["by_site"].items()),
        _fit_row("**All**", fit["all"]),
        "",
        "## Coverage, leaving one site out",
        "",
        f"How: {cov['method']}. The quantiles are signed cumulative errors in percent of the predicted "
        "baseline; the interval of a saving fraction f is [f - q_hi, f - q_lo].",
        "",
        *_coverage_table(cov, target),
        "",
        "Above the band is conservative (the interval is wider than it needs to be); below it, the interval "
        "is too narrow for that site's change between years. Calibrated on all "
        f"{everyone['calibration_units']} units, the interval runs from q_lo = {everyone['q_lo_pct']:.1f} % "
        f"to q_hi = {everyone['q_hi_pct']:.1f} % of the predicted baseline, so a saving must exceed about "
        f"{everyone['q_hi_pct']:.0f} % of the predicted cooling before its interval clears zero: the minimum "
        "detectable saving on these meters.",
        "",
        "### Sensitivity: only baselines that meet Guideline 14",
        "",
        f"{sens['label'][0].upper()}{sens['label'][1:]}. It changes the calibration set, not the method.",
        "",
        *_coverage_table(sens, target),
        "",
        f"Calibrated on all {sens['all_units']['calibration_units']} such units, q_lo = "
        f"{sens['all_units']['q_lo_pct']:.1f} % and q_hi = {sens['all_units']['q_hi_pct']:.1f} %: a saving "
        f"would need to exceed about {sens['all_units']['q_hi_pct']:.0f} % of the predicted cooling.",
        "",
        *_recovery_lines(summary["recovery"]),
        "",
        "## Limits",
        "",
        "- Real buildings in Arizona, Texas and Florida, not in the Gulf. No intervention is known on these "
        "meters, but none is ruled out either: a real change in 2017 counts as model error and widens the "
        "interval.",
        "- Leaving one site out holds out space, not time. Every unit spans 2016 to 2017, so a shift all "
        "three sites shared that year is in the calibration too; a subject in another year meets a shift "
        "these units did not share, and two years of data cannot test that. Within each unit, every fit "
        "timestamp is earlier than every scored timestamp (checked in code).",
        f"- {fit['all']['meets_g14_2017']} of {fit['all']['meters']} baselines meet Guideline 14 on 2017. "
        "The calibration keeps every unit, which makes the interval wider rather than flattering it.",
        "- The binomial interval treats meters as independent. Meters at one site share its weather, so the "
        "real uncertainty of each coverage figure is larger.",
    ]
    return "\n".join(lines) + "\n"


_CSV_COLUMNS = (
    "meter",
    "site",
    "n_params",
    "cv_rmse_2016_pct",
    "nmbe_2016_pct",
    "meets_g14_2016",
    "cv_rmse_2017_pct",
    "nmbe_2017_pct",
    "meets_g14_2017",
    "predicted_kwh",
    "metered_kwh",
    "error_pct",
    "loso_q_lo_pct",
    "loso_q_hi_pct",
    "loso_covered",
    "g14_fsu_covered",
)


def meters_csv(units: Sequence[PlaceboUnit], alpha: float = ALPHA) -> str:
    """One row per meter: its Guideline 14 statistics, its placebo error and whether it is covered."""
    loso = leave_one_group_out([u.site for u in units], [u.error for u in units], alpha)
    bounds = {c.group: c.bounds for c in loso}
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(_CSV_COLUMNS)
    for u in sorted(units, key=lambda unit: (unit.site, unit.meter)):
        b = bounds[u.site]
        writer.writerow(
            (
                u.meter,
                u.site,
                u.placebo.n_params,
                f"{u.placebo.cv_rmse:.3f}",
                f"{u.placebo.nmbe:.3f}",
                u.meets_g14_baseline,
                f"{u.test.cv_rmse_pct:.3f}",
                f"{u.test.nmbe_pct:.3f}",
                u.meets_g14_test,
                f"{u.placebo.baseline_kwh:.1f}",
                f"{u.placebo.actual_kwh:.1f}",
                f"{100 * u.error:.3f}",
                f"{100 * b.low:.3f}",
                f"{100 * b.high:.3f}",
                b.covers(u.error),
                _fsu_covers(u),
            )
        )
    return buffer.getvalue()


def write_reports(out: Path, summary: Mapping[str, Any], units: Sequence[PlaceboUnit]) -> list[Path]:
    """JSON (read by ``barid.export.proofs``), Markdown and the per-meter CSV, as deterministic bytes."""
    out.mkdir(parents=True, exist_ok=True)
    files = {
        REPORT_JSON: json.dumps(summary, indent=1, ensure_ascii=False, allow_nan=False) + "\n",
        REPORT_MD: markdown(summary),
        REPORT_CSV: meters_csv(units),
    }
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8")
    return [out / name for name in files]


def run(out: Path = REPORT_DIR, data: Bdg2 | None = None) -> dict[str, Any]:
    """Fit every frozen calibration meter, measure coverage and recovery, and write the reports."""
    data = data or Bdg2()
    require_zenodo(data.root)  # the reports are committed: CC BY 4.0 data only
    meters = calibration_meters()
    units = placebo_units(data, meters)
    summary = summarise(units, len(meters))
    write_reports(out, summary, units)
    return summary


# --- The same interval on the twins' placebo units (simulated) --------------------------------
#
# The twins re-run their 2025 calendar with no fix under each ERA5 weather year 2016-2025
# (``barid twin placebo``), so a unit is a meter fitted on one weather year and scored on the next.
# Their truth is zero by construction. Here each unit is scored exactly as a subject is: the same
# candidates, picked by the lowest baseline CV(RMSE), and the saving summed over the subject's
# window only. Coverage is tested leaving one weather pair out, so a pair's units never
# calibrate their own interval; units of one pair share their weather shift.

PLACEBO_JSON = "placebo_calibration.json"
PLACEBO_MD = "placebo_calibration.md"
PLACEBO_CSV = "placebo_calibration_units.csv"
PLACEBO_COMMAND = "uv run barid twin placebo && uv run barid mv placebo"
PLACEBO_UNITS = REPORT_DIR / PLACEBO_CSV
PLACEBO_REPORT = f"reports/mv/calibration/{PLACEBO_JSON}"
"""Where an Outcome says its coverage evidence is, relative to the repository root."""
"""The scored units, committed: a build calibrates its subjects from this file, not the simulator."""
EVERY_HOUR = "every hour, every day"
"""The window of a whole-year saving, the only one every twin is scored on."""


@dataclass(frozen=True, slots=True)
class TwinScore:
    """One placebo unit scored over one window: the saving it shows where the truth is zero."""

    unit: str
    twin: str
    meter: str
    role: str
    fit_year: int
    predict_year: int
    window: str
    selected: str
    cv_rmse: float
    nmbe: float
    predicted_kwh: float
    metered_kwh: float

    @property
    def pair(self) -> str:
        return f"{self.fit_year}-{self.predict_year}"

    @property
    def error(self) -> float:
        """The signed cumulative error: the saving fraction a no-fix unit shows."""
        return (self.predicted_kwh - self.metered_kwh) / self.predicted_kwh

    @property
    def meets_g14_baseline(self) -> bool:
        return self.cv_rmse <= HOURLY.cv_rmse_pct and abs(self.nmbe) <= HOURLY.nmbe_pct


_TWIN_COLUMNS = tuple(f.name for f in fields(TwinScore))


def twin_scores_csv(scores: Sequence[TwinScore]) -> str:
    """Every scored unit and window, one row each, as deterministic bytes."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow((*_TWIN_COLUMNS, "error_pct"))
    for s in sorted(scores, key=lambda x: (x.window, x.twin, x.role, x.meter, x.fit_year)):
        writer.writerow(
            (
                *(getattr(s, c) for c in _TWIN_COLUMNS[:8]),
                f"{s.cv_rmse:.3f}",
                f"{s.nmbe:.3f}",
                f"{s.predicted_kwh:.1f}",
                f"{s.metered_kwh:.1f}",
                f"{100 * s.error:.4f}",
            )
        )
    return buffer.getvalue()


def read_twin_scores(path: Path = PLACEBO_UNITS) -> list[TwinScore]:
    """The committed scored units (:func:`twin_scores_csv`)."""
    if not path.exists():
        msg = f"{path}: no placebo calibration; run `{PLACEBO_COMMAND}` and commit its reports"
        raise FileNotFoundError(msg)
    with path.open(encoding="utf-8", newline="") as handle:
        return [
            TwinScore(
                unit=row["unit"],
                twin=row["twin"],
                meter=row["meter"],
                role=row["role"],
                fit_year=int(row["fit_year"]),
                predict_year=int(row["predict_year"]),
                window=row["window"],
                selected=row["selected"],
                cv_rmse=float(row["cv_rmse"]),
                nmbe=float(row["nmbe"]),
                predicted_kwh=float(row["predicted_kwh"]),
                metered_kwh=float(row["metered_kwh"]),
            )
            for row in csv.DictReader(handle)
        ]


def _group(scores: Iterable[TwinScore], twin: str, role: str, window: str) -> list[TwinScore]:
    return [s for s in scores if s.twin == twin and s.role == role and s.window == window]


def twin_bounds(
    scores: Iterable[TwinScore],
    twin: str,
    role: str,
    window: str,
    alpha: float = ALPHA,
    *,
    leave_out: str | None = None,
) -> Bounds | None:
    """The interval a subject of ``twin`` and ``role`` uses on ``window``: every such unit calibrates it.

    ``leave_out`` is a weather pair (``fit-predict``, as :attr:`TwinScore.pair`) whose units are
    dropped first. A placebo unit on the fix's own weather years is the no-fix version of the same
    years, which a real measurement can never have, so a subject passes its own pair.

    None when the window was never scored or has fewer than :func:`min_units` units.
    """
    group = [s for s in _group(scores, twin, role, window) if s.pair != leave_out]
    return conformal_bounds([s.error for s in group], alpha) if group else None


def twin_evidence(summary: Mapping[str, Any], twin: str, role: str, window: str) -> float | None:
    """The held-out coverage (percent) the report found for ``twin`` and ``role`` on ``window``."""
    for w in summary.get("windows", []):
        if w["key"] == window:
            row = w["by_group"].get(f"{twin} {role}", {})
            return float(row["coverage_pct"]) if row.get("validated") else None
    return None


def real_meter_bounds(path: Path = REPORT_DIR / REPORT_JSON) -> Bounds | None:
    """The interval calibrated on the real meters whose baseline meets Guideline 14, for scale."""
    if not path.exists():
        return None
    q = json.loads(path.read_text(encoding="utf-8"))["sensitivity"]["all_units"]
    return Bounds(low=q["q_lo_pct"] / 100.0, high=q["q_hi_pct"] / 100.0, units=int(q["calibration_units"]))


def read_twin_summary(path: Path = REPORT_DIR / PLACEBO_JSON) -> dict[str, Any] | None:
    """The committed twin calibration report, or None before it is first written."""
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _validated(group: Sequence[TwinScore], alpha: float) -> list[GroupCoverage] | None:
    """Leave-one-weather-pair-out coverage, or None when a pair's complement is too small to calibrate."""
    pairs = [s.pair for s in group]
    largest = max(pairs.count(p) for p in set(pairs))
    if len(group) - largest < min_units(alpha):
        return None
    return leave_one_group_out(pairs, [s.error for s in group], alpha)


def _twin_window(scores: Sequence[TwinScore], window: str, alpha: float) -> dict[str, Any]:
    """Coverage of one window: by twin and role, by meter role over both twins, and pooled."""
    groups = sorted({(s.twin, s.role) for s in scores if s.window == window})
    by_group: dict[str, Any] = {}
    covered: dict[str, list[int]] = {}
    for twin, role in groups:
        group = _group(scores, twin, role, window)
        name = f"{twin} {role}"
        bounds = conformal_bounds([s.error for s in group], alpha)
        held = _validated(group, alpha)
        if held is None or bounds is None:
            by_group[name] = {
                "units": len(group),
                "validated": False,
                "note": "too few units to calibrate alone",
            }
            continue
        hit, n = sum(c.covered for c in held), sum(c.units for c in held)
        by_group[name] = {
            **_coverage(hit, n),
            "validated": True,
            "by_pair": {c.group: {"units": c.units, "covered": c.covered} for c in held},
            "subject_interval": _bounds(bounds),
            "meets_g14_baseline": sum(s.meets_g14_baseline for s in group),
        }
        tally = covered.setdefault(role, [0, 0])
        tally[0] += hit
        tally[1] += n
    pooled = [sum(t[0] for t in covered.values()), sum(t[1] for t in covered.values())]
    return {
        "key": window,
        "by_group": by_group,
        "by_role": {role: _coverage(*t) for role, t in sorted(covered.items())},
        "pooled": _coverage(*pooled) if pooled[1] else None,
    }


def twin_summary(
    scores: Sequence[TwinScore],
    plans: Mapping[str, Sequence[str]],
    placebo: Mapping[str, Any],
    real: Mapping[str, Any] | None = None,
    alpha: float = ALPHA,
    *,
    hotel: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Every figure of the twin calibration report.

    ``plans`` maps each scored window to the interventions whose frozen plan uses it;
    ``placebo`` is the twins' placebo report (``reports/twin/placebo.json``); ``real`` the BDG2
    calibration summary, quoted beside the twins' coverage; ``hotel`` :func:`hotel_answer`.
    """
    windows = sorted({s.window for s in scores}, key=lambda w: (w != EVERY_HOUR, w))
    return {
        "title": "Savings interval calibrated on the twins' no-fix placebo units (simulated)",
        "reproduce": PLACEBO_COMMAND,
        "data": {
            "simulated": True,
            "source": "the twins' weather-swap placebo runs: their 2025 calendar under ERA5 weather years "
            f"{min(s.fit_year for s in scores)}-{max(s.predict_year for s in scores)}, no fix, "
            "true saving zero",
            "placebo_report": "reports/twin/placebo.json",
            "placebo_digest": placebo.get("outputs", {}).get("digest"),
        },
        "estimator": "each unit fitted on its first weather year by the subject's own candidates (lowest "
        "baseline CV(RMSE)) and scored on the next; the saving is summed over the window only",
        "method": "split conformal on the signed cumulative error of no-fix units of the subject's twin and "
        "meter role, scored over the subject's window; the interval of a saving s over a predicted baseline "
        "P is [s - q_hi P, s - q_lo P]",
        "validation": "leave one weather pair out: calibrate on the other pairs' units of the same twin and "
        "role, count the held-out pair's units whose interval holds their zero saving",
        "level_pct": _pct(1.0 - alpha, 1),
        "target": {"coverage_pct": TARGET_PCT, "tolerance_pct": TOLERANCE_PCT},
        "units": len({s.unit for s in scores}),
        "windows": [{**_twin_window(scores, w, alpha), "plans": sorted(plans.get(w, ()))} for w in windows],
        "real_meters": None
        if real is None
        else {
            "source": f"reports/mv/calibration/{REPORT_JSON}",
            "method": "leave one site out",
            **real["coverage"]["pooled"],
            "g14_baseline_only": real["sensitivity"]["pooled"],
        },
        **({} if hotel is None else {"hotel": dict(hotel)}),
    }


def hotel_answer(scenario: Mapping[str, Any], scores: Sequence[TwinScore]) -> dict[str, Any]:
    """Whether the hotel twin holds a dated fix to measure, and what it would need if not."""
    fixes = [i["id"] for i in scenario.get("interventions", [])]
    faults = [f"{s['id']} ({s['start']} to {s['end']})" for s in scenario.get("scenarios", [])]
    by_role = Counter(s.role for s in scores if s.twin == "hotel" and s.window == EVERY_HOUR)
    roles = ", ".join(f"{n} {role.replace('_', ' ')}" for role, n in sorted(by_role.items()))
    needs = [
        "a work order: an Intervention with its start date, the entities it is APPLIED_TO and its "
        "baseline and reporting periods, so a plan can be derived and frozen at approval;",
        "a baseline before that date long enough to cover the year's occupancy range (twelve months), and a "
        "reporting period after it with the same, unfaulted operation;",
        "room-nights per day as a model feature: the graph holds them as RoomStay arrive and depart dates, "
        "but the placebo runs keep one year's bookings under every weather year, so an interval calibrated "
        "on them would not cover a change in occupancy; placebo runs with resampled bookings would;",
        "the same run with the fix withheld, kept per meter, as the simulated truth;",
        f"at least {min_units()} placebo units per meter role that can be validated alone (it has {roles} "
        "units over the weather pairs; the riser and building roles fall short), or more weather pairs.",
    ]
    if not fixes:
        return {
            "dated_fix": None,
            "finding": "The hotel twin has no dated fix to measure. Its scenarios are planted faults, each "
            f"with a start and an end ({'; '.join(faults)}), and none is a work order. No fix is invented "
            "here.",
            "needs": needs,
        }
    return {
        "dated_fix": fixes,
        "finding": f"The hotel twin has a dated fix to measure: {', '.join(fixes)}, a work order with its "
        "periods and the same run with it withheld. A fix on an air unit is calibrated on the hotel's "
        "air-unit units; a guest-room fix (on a riser) or the whole building still has too few units, so it "
        "gets no calibrated interval. What those would still need:",
        "needs": needs[2:3] + needs[4:],
    }


def _cov_cell(row: Mapping[str, Any] | None) -> str:
    if row is None or not row.get("validated", True):
        return "too few units"
    low, high = row["binomial_95_pct"]
    return f"{row['covered']} / {row['units']} = **{row['coverage_pct']:.1f} %** ({low:.1f} to {high:.1f} %)"


def twin_markdown(summary: Mapping[str, Any]) -> str:
    """The report a person reads; every figure comes from :func:`twin_summary`."""
    target, real = summary["target"], summary["real_meters"]
    goal = f"{target['coverage_pct']} % ± {target['tolerance_pct']} %"
    lines = [
        f"# {summary['title']}",
        "",
        f"Generated by `{summary['reproduce']}`. Simulated data: {summary['data']['source']} "
        f"({summary['units']} units; placebo build digest `{summary['data']['placebo_digest']}`).",
        "",
        f"Method: {summary['method']}. Estimator: {summary['estimator']}. "
        f"Validation: {summary['validation']}. "
        f"Target: {goal} on every row.",
        "",
        "## Coverage of the 90 % interval",
        "",
        "| Window | Plans | Building | Air unit | Pooled |",
        "|---|---|---|---|---|",
    ]
    for w in summary["windows"]:
        roles = w["by_role"]
        lines.append(
            f"| {w['key']} | {', '.join(w['plans']) or '-'} | {_cov_cell(roles.get(BUILDING))} "
            f"| {_cov_cell(roles.get(UNIT))} | {_cov_cell(w['pooled'])} |"
        )
    if real is not None:
        lines += [
            "",
            f"Real meters, for comparison (BDG2, {real['method']}, every hour of a year): "
            f"{real['covered']} / {real['units']} = **{real['coverage_pct']:.1f} %**; on the "
            f"{real['g14_baseline_only']['units']} whose baseline meets Guideline 14: "
            f"{real['g14_baseline_only']['coverage_pct']:.1f} %. Source: `{real['source']}`.",
        ]
    lines += ["", "## By twin and meter role", ""]
    for w in summary["windows"]:
        lines += [
            f"### {w['key']}",
            "",
            "| Twin and role | Coverage, one weather pair held out | Subject interval q_lo to q_hi "
            "(all units) | Baselines meeting G14 |",
            "|---|---|---|---:|",
        ]
        for name, row in w["by_group"].items():
            if not row["validated"]:
                lines.append(f"| {name} | {row['units']} units: {row['note']} | | |")
                continue
            q = row["subject_interval"]
            lines.append(
                f"| {name} | {_cov_cell(row)} | {q['q_lo_pct']:.2f} % to {q['q_hi_pct']:.2f} % "
                f"({q['calibration_units']} units) | {row['meets_g14_baseline']} / {row['units']} |"
            )
        lines.append("")
    lines += [
        "## Limits",
        "",
        "- Simulated: the twins are fictional; only their weather is real. Coverage here shows the method "
        "is honest on the twin, not that a real building's interval would be as narrow; the real-meter row "
        "is the evidence for that, and it is wider.",
        "- A placebo unit changes only its weather. Its calendar, occupancy and equipment are the same in "
        "both years, so a subject whose use changes between years (a new timetable, a new tenant) meets an "
        "error these units do not hold.",
        "- The units of one weather pair share its shift, and every meter of a twin shares its weather: the "
        "binomial interval treats them as independent, so the real uncertainty of each coverage figure is "
        "larger.",
        "- The subject windows were laid on the placebo calendar by month and day; the subject's own year "
        "has its own breaks and Ramadan dates.",
    ]
    hotel = summary.get("hotel")
    if hotel is not None:
        lead = [] if hotel["dated_fix"] else ["", "To measure one, the twin would need:"]
        lines += ["", "## The hotel", "", hotel["finding"], *lead, ""]
        lines += [f"- {need}" for need in hotel["needs"]]
    return "\n".join(lines) + "\n"


def write_twin_reports(
    out: Path, summary: Mapping[str, Any], scores: Sequence[TwinScore] | None
) -> list[Path]:
    """JSON, Markdown and the scored units (which builds read), as deterministic bytes.

    ``scores`` None keeps the committed units file as it is (a summary of the same scores again).
    """
    out.mkdir(parents=True, exist_ok=True)
    files = {
        PLACEBO_JSON: json.dumps(summary, indent=1, ensure_ascii=False, allow_nan=False) + "\n",
        PLACEBO_MD: twin_markdown(summary),
        **({} if scores is None else {PLACEBO_CSV: twin_scores_csv(scores)}),
    }
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8")
    return [out / name for name in files]


if __name__ == "__main__":
    pooled = run()["coverage"]["pooled"]
    print(f"pooled coverage {pooled['coverage_pct']} % over {pooled['units']} meters; wrote {REPORT_DIR}")
