"""Guideline 14 verification of a planted intervention on the simulated campus.

The campus scenario names, for each intervention, the meter to verify and the baseline and
reporting windows. This module fits TOWT to the baseline window of that meter (with the
weather station's outdoor temperature), projects it over the reporting window, and reports
avoided energy with its Guideline 14 uncertainty. Because the campus is simulated, the true
saving is known from the counterfactual run (the same campus with the intervention
withheld), so the report can say whether the interval contains it. Every number here is
labelled simulated: it shows the method works, not what a real Doha building would save.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from barid.mv.metrics import HOURLY
from barid.mv.savings import BaselineEvidence, SavingsResult, verify_savings
from barid.mv.svg import Svg, fmt, nice_ticks
from barid.mv.towt import TOWTFit

__all__ = ["MVPlan", "Verification", "chart", "markdown", "plan_from_scenario", "read_series", "verify"]


@dataclass(frozen=True, slots=True)
class MVPlan:
    intervention: str
    title: str
    building: str
    meter: str
    temperature: str
    baseline: tuple[dt.date, dt.date]
    reporting: tuple[dt.date, dt.date]


def _date(value: object) -> dt.date:
    return value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value))


def plan_from_scenario(path: Path, intervention: str) -> MVPlan:
    """Read one intervention's M&V plan from a campus scenario YAML."""
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    for item in raw.get("interventions", []):
        if item.get("id") == intervention:
            mv = item["mv"]
            return MVPlan(
                intervention=intervention,
                title=str(item.get("title", intervention)),
                building=str(item.get("building", "")),
                meter=str(mv["meter"]),
                temperature=f"{raw['weather_station']['id']}.OAT",
                baseline=(_date(mv["baseline"][0]), _date(mv["baseline"][1])),
                reporting=(_date(mv["reporting"][0]), _date(mv["reporting"][1])),
            )
    msg = f"{path}: no intervention {intervention!r}"
    raise LookupError(msg)


def read_series(path: Path) -> pd.DataFrame:
    """Wide hourly streams (one column per stream id) from Parquet or CSV, indexed by time."""
    if path.suffix == ".parquet":
        frame = pd.read_parquet(path)
    else:
        frame = pd.read_csv(path, index_col=0, parse_dates=[0])
    if "timestamp" in frame.columns:
        frame = frame.set_index("timestamp")
    frame.index = pd.DatetimeIndex(frame.index)
    return frame.sort_index()


def _window(frame: pd.DataFrame, window: tuple[dt.date, dt.date]) -> pd.DataFrame:
    days = np.array(pd.DatetimeIndex(frame.index).date)
    return frame.loc[(days >= window[0]) & (days <= window[1])]


@dataclass(frozen=True, slots=True)
class Verification:
    plan: MVPlan
    result: SavingsResult
    model: TOWTFit
    weekly: pd.DataFrame
    """Per week: actual_kwh, baseline_kwh (fitted or projected), band_kwh, period."""
    daily: pd.DataFrame
    """Per reporting day: baseline_kwh and actual_kwh (the explorer's M&V series)."""
    true_saved_kwh: float | None

    @property
    def truth_in_interval(self) -> bool | None:
        if self.true_saved_kwh is None:
            return None
        return self.result.ci_low <= self.true_saved_kwh <= self.result.ci_high

    def as_dict(self, *, simulated: bool) -> dict[str, Any]:
        out: dict[str, Any] = {
            "intervention": self.plan.intervention,
            "title": self.plan.title,
            "building": self.plan.building,
            "meter": self.plan.meter,
            "temperature_stream": self.plan.temperature,
            "baseline_window": [d.isoformat() for d in self.plan.baseline],
            "reporting_window": [d.isoformat() for d in self.plan.reporting],
            "simulated": simulated,
            **self.result.as_properties(),
            "baseline_meets_g14": bool(
                self.result.cv_rmse <= HOURLY.cv_rmse_pct and abs(self.result.nmbe) <= HOURLY.nmbe_pct
            ),
        }
        if self.true_saved_kwh is not None:
            out["true_saved_kwh"] = round(self.true_saved_kwh, 1)
            out["true_in_interval"] = self.truth_in_interval
            out["error_vs_truth_pct"] = round(100.0 * (self.result.saved_kwh / self.true_saved_kwh - 1.0), 2)
        return out


def _frame(series: pd.DataFrame, plan: MVPlan, window: tuple[dt.date, dt.date]) -> pd.DataFrame:
    for column in (plan.meter, plan.temperature):
        if column not in series.columns:
            msg = f"series has no column {column!r}"
            raise KeyError(msg)
    part = _window(series, window)
    return pd.DataFrame({"temperature_c": part[plan.temperature], "load_kwh": part[plan.meter]})


def _weekly(
    frame: pd.DataFrame, prediction: np.ndarray[Any, np.dtype[np.float64]], evidence: BaselineEvidence | None
) -> pd.DataFrame:
    data = pd.DataFrame(
        {"actual_kwh": frame["load_kwh"].to_numpy(dtype=float), "baseline_kwh": prediction}, index=frame.index
    ).dropna()
    weeks = pd.DatetimeIndex(data.index).to_period("W").start_time
    grouped = data.groupby(weeks)
    sums = pd.DataFrame(grouped.sum())
    hours = grouped.size().to_numpy(dtype=int)
    baseline = sums["baseline_kwh"].to_numpy(dtype=float)
    if evidence is None:
        band = np.zeros_like(baseline)
    else:
        rel = [
            BaselineEvidence(evidence.cv, evidence.n, evidence.n_params, int(h), evidence.rho) for h in hours
        ]
        band = np.array([e.relative_uncertainty(0.90) for e in rel]) * baseline
    return pd.DataFrame(
        {
            "actual_kwh": sums["actual_kwh"].to_numpy(dtype=float),
            "baseline_kwh": baseline,
            "hours": hours,
            "band_kwh": band,
        },
        index=sums.index,
    )


def verify(
    series: pd.DataFrame,
    plan: MVPlan,
    *,
    counterfactual: pd.DataFrame | None = None,
    confidence: float = 0.90,
) -> Verification:
    """Run the Guideline 14 verification for one plan; ``counterfactual`` gives the truth."""
    baseline, reporting = _frame(series, plan, plan.baseline), _frame(series, plan, plan.reporting)
    result, model = verify_savings(baseline, reporting, confidence=confidence)
    base_idx, rep_idx = pd.DatetimeIndex(baseline.index), pd.DatetimeIndex(reporting.index)
    fitted = model.predict(base_idx, baseline["temperature_c"])
    projected = model.predict(rep_idx, reporting["temperature_c"])
    evidence = BaselineEvidence(result.cv_rmse / 100.0, result.n_baseline, result.n_params, 1, result.rho)
    before = _weekly(baseline, fitted, None).assign(period="baseline")
    after = _weekly(reporting, projected, evidence).assign(period="reporting")
    daily_frame = pd.DataFrame(
        {"baseline_kwh": projected, "actual_kwh": reporting["load_kwh"].to_numpy(dtype=float)}, index=rep_idx
    ).dropna()
    daily = pd.DataFrame(daily_frame.groupby(pd.DatetimeIndex(daily_frame.index).date).sum()).round(2)
    daily.index.name = "day"
    truth = None
    if counterfactual is not None:
        withheld = _window(counterfactual, plan.reporting)[plan.meter]
        actual = reporting["load_kwh"]
        valid = np.isfinite(projected) & actual.notna().to_numpy()
        truth = float((withheld.to_numpy(dtype=float) - actual.to_numpy(dtype=float))[valid].sum())
    return Verification(plan, result, model, pd.concat([before, after]), daily, truth)


def markdown(v: Verification, *, simulated: bool) -> str:
    r, plan = v.result, v.plan
    label = "simulated" if simulated else "measured"
    meets = r.cv_rmse <= HOURLY.cv_rmse_pct and abs(r.nmbe) <= HOURLY.nmbe_pct
    lines = [
        f"# M&V verification of {plan.intervention} ({label})",
        "",
        f"**{plan.title}** on meter `{plan.meter}` ({plan.building}). Generated by `barid mv verify`.",
        "",
    ]
    if simulated:
        lines += [
            "> Simulated data. The campus, its loads and this saving come from the Barid twin driven by real "
            "Doha ERA5 weather; they demonstrate the verification method and are not a measured Doha saving.",
            "",
        ]
    lines += [
        f"TOWT is fitted to the baseline window {plan.baseline[0]} to {plan.baseline[1]} "
        f"({r.n_baseline} hours, p = {r.n_params}) with `{plan.temperature}` and projected over the "
        f"reporting window {plan.reporting[0]} to {plan.reporting[1]} ({r.n_reporting} hours).",
        "",
        "| Quantity | Value |",
        "|---|---:|",
        f"| Baseline CV(RMSE) (n - p) | {r.cv_rmse:.1f} % "
        f"({'meets' if meets else 'fails'} Guideline 14 hourly) |",
        f"| Baseline NMBE (n - p) | {r.nmbe:.2f} % |",
        f"| Adjusted baseline, reporting period | {r.baseline_kwh:,.0f} kWh |",
        f"| Actual, reporting period | {r.actual_kwh:,.0f} kWh |",
        f"| Avoided energy | **{r.saved_kwh:,.0f} kWh ({r.saved_pct:.1f} %)** |",
        f"| {round(100 * r.confidence)} % interval | {r.ci_low:,.0f} to {r.ci_high:,.0f} kWh |",
        f"| FSU at 68 % (Guideline 14 asks < 50 %) | {100 * r.fsu_68:.1f} % |",
        f"| Residual lag-1 autocorrelation | {r.rho:.2f} |",
    ]
    if v.true_saved_kwh is not None:
        inside = "inside" if v.truth_in_interval else "outside"
        lines += [
            f"| True saving (counterfactual run) | {v.true_saved_kwh:,.0f} kWh, {inside} the interval |",
        ]
    lines += [
        "",
        f"![Weekly baseline and actual for {plan.meter}](campus_{plan.intervention}.svg)",
        "",
        "The interval uses the Guideline 14 fractional-savings-uncertainty formula with the "
        "autocorrelation correction (effective sample size n(1 - rho)/(1 + rho)); it covers model "
        "uncertainty of the baseline, not meter error.",
    ]
    return "\n".join(lines) + "\n"


def chart(v: Verification, *, simulated: bool) -> str:
    """Weekly actual vs fitted/projected baseline, with the 90 % band over the reporting period."""
    weekly = v.weekly
    width, height, left, right, top, bottom = 760, 340, 64, 20, 64, 40
    xs = pd.DatetimeIndex(weekly.index)
    ns = xs.as_unit("ns").asi8
    t0, t1 = int(ns.min()), int(ns.max())
    actual = weekly["actual_kwh"].to_numpy(dtype=float)
    baseline = weekly["baseline_kwh"].to_numpy(dtype=float)
    band = weekly["band_kwh"].to_numpy(dtype=float)
    reporting = (weekly["period"] == "reporting").to_numpy()
    ticks = nice_ticks(0.0, float(max(actual.max(), (baseline + band).max())))
    ytop = ticks[-1]

    def x(index: pd.DatetimeIndex) -> list[float]:
        stamps = index.as_unit("ns").asi8
        return [left + (int(t) - t0) / max(t1 - t0, 1) * (width - left - right) for t in stamps]

    def y(values: np.ndarray[Any, np.dtype[np.float64]]) -> list[float]:
        return [top + (1 - float(value) / ytop) * (height - top - bottom) for value in values]

    label = "simulated" if simulated else "measured"
    svg = Svg(
        width,
        height,
        f"{v.plan.intervention}: weekly chilled-water energy, baseline vs actual ({label})",
        "Weekly kWh of the verified meter: actual, the TOWT baseline fitted then projected, and the "
        "Guideline 14 90 % uncertainty band over the reporting period.",
    )
    svg.text(
        left,
        22,
        f"{v.plan.meter}: weekly energy, baseline vs actual ({label})",
        cls="ink",
        size=15,
        weight="600",
    )
    svg.legend(left, 44, [("s1", "Actual"), ("s2", "TOWT baseline (fitted, then projected)")], kind="line")
    for tick, ty in zip(ticks, y(np.asarray(ticks)), strict=True):
        svg.line(left, ty, width - right, ty, "grid")
        svg.text(left - 8, ty + 4, f"{tick:,.0f}", cls="muted", size=11, anchor="end")
    svg.line(left, height - bottom, width - right, height - bottom, "axis")
    svg.text(12, top - 8, "kWh / week", cls="muted", size=11)
    rx = x(xs[reporting])
    svg.band(
        list(zip(rx, y(baseline[reporting] + band[reporting]), strict=True)),
        list(zip(rx, y(baseline[reporting] - band[reporting]), strict=True)),
        "s2",
    )
    start = pd.DatetimeIndex([pd.Timestamp(v.plan.reporting[0])])
    if xs.tz is not None:
        start = start.tz_localize(xs.tz)
    sx = x(start)[0]
    svg.line(sx, top, sx, height - bottom, "axis")
    svg.text(sx + 6, top + 12, f"{v.plan.intervention} applied {v.plan.reporting[0]}", cls="ink2", size=11)
    for mask in (~reporting, reporting):
        px = x(xs[mask])
        svg.polyline(list(zip(px, y(baseline[mask]), strict=True)), "s2 line", "TOWT baseline")
        svg.polyline(list(zip(px, y(actual[mask]), strict=True)), "s1 line", "Actual")
    quarters = pd.date_range(xs.normalize()[0], xs[-1], freq="QS")
    for qx, q in zip(x(quarters), quarters, strict=True):
        svg.text(qx, height - bottom + 18, f"{q:%b %Y}", cls="muted", size=11, anchor="middle")
    r = v.result
    svg.text(
        width - right,
        height - 6,
        f"Avoided {fmt(r.saved_kwh / 1000)} MWh ({fmt(r.saved_pct)} %), 90 % interval "
        f"{fmt(r.ci_low / 1000)} to {fmt(r.ci_high / 1000)} MWh",
        cls="ink2",
        size=11,
        anchor="end",
    )
    return svg.render()
