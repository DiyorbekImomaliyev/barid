"""Measuring a planted fix on the simulated campus, on its frozen plan, with a calibrated interval.

Each intervention's plan (:mod:`barid.mv.plan`) names the meter where the fix acts, the baseline
and reporting periods, the day types and hours it acts in, and the candidate baselines. This
module fits the candidates on the baseline period of that meter (with the weather station's
outdoor air), picks the one with the lowest baseline CV(RMSE), projects it over the reporting
period and sums the avoided energy over the plan's window. The headline interval is calibrated
on the twins' no-fix placebo units of the same meter role over the same window
(:mod:`barid.mv.calibrate`); the Guideline 14 interval stays beside it. A unit's saving is also
measured on its building's meter, on the same window, and reported beside it.

Because the campus is simulated, the true saving is known from the counterfactual run (the same
campus with the intervention withheld), so the report checks each estimate against it. Every
number here is labelled simulated: it shows the method works, not what a real Doha building
would save.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from barid.mv.calibrate import (
    PLACEBO_REPORT,
    REPORT_JSON,
    Bounds,
    CalibratedInterval,
    TwinScore,
    calibrated_interval,
    twin_bounds,
    twin_evidence,
)
from barid.mv.impact import DEFAULT_FACTORS, KWH_TH_PER_TR_HOUR, MeterKind, impact, meter_unit, whole_kwh
from barid.mv.outcome import (
    Calibration,
    Measurement,
    baseline_meets_g14,
    calibrated_verdict,
    outcome_properties,
    verdict,
)
from barid.mv.plan import (
    BUILDING,
    CANDIDATES,
    HOTEL_CANDIDATES,
    MODE_PERIODS,
    PLACEBO_CONFORMAL,
    SENSITIVITY,
    Candidate,
    MVPlan,
    Window,
    calibration_key,
    campus_day_types,
    campus_modes,
    driver_stream,
    model_frame,
    span_mask,
)
from barid.mv.savings import BaselineEvidence, SavingsResult, fit_baseline, verify_savings
from barid.mv.towt import ModalTOWTFit, TOWTFit
from barid.stats.metrics import HOURLY, fit_metrics
from barid.stats.svg import Svg, fmt, nice_ticks

__all__ = [
    "EVERY_DAY",
    "PlaceboWindow",
    "Verification",
    "calibration_for",
    "chart",
    "markdown",
    "measure",
    "minimum_detectable",
    "read_series",
    "score_twin_placebos",
    "self_checks",
    "site_of",
    "true_saving",
    "verify",
]

DayTypes = Callable[[pd.DatetimeIndex], np.ndarray[Any, np.dtype[np.object_]]]
LONG_COLUMNS = ("timestamp", "stream_id", "value")


def _read_one(path: Path) -> pd.DataFrame:
    frame = pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path)
    if all(c in frame.columns for c in LONG_COLUMNS):  # long form, as the twin writes it
        frame = frame.assign(stream_id=frame["stream_id"].astype(str)).pivot_table(
            index="timestamp", columns="stream_id", values="value", aggfunc="first", observed=True
        )
        frame.columns = [str(c) for c in frame.columns]
        return frame.astype(float)
    first = str(frame.columns[0])
    return frame.set_index("timestamp" if "timestamp" in frame.columns else first)


def read_series(*paths: Path) -> pd.DataFrame:
    """Hourly streams as one wide frame (a column per stream id), from long or wide Parquet/CSV files."""
    frames = [_read_one(p) for p in paths]
    for frame in frames:
        frame.index = pd.DatetimeIndex(frame.index)
    joined = pd.concat(frames, axis=1)
    joined.index = pd.DatetimeIndex(joined.index)
    return joined.sort_index()


def true_saving(ground_truth: Path, intervention: str) -> float | None:
    """The twin's noise-free chilled-water saving for ``intervention``, if its report lists one."""
    if not ground_truth.exists():
        return None
    data: dict[str, Any] = json.loads(ground_truth.read_text(encoding="utf-8"))
    for item in data.get("interventions", []):
        if item.get("id") == intervention:
            value = item.get("savings", {}).get("chw_kwh_th")
            return None if value is None else float(value)
    return None


def _window(frame: pd.DataFrame, window: tuple[dt.date, dt.date]) -> pd.DataFrame:
    days = np.array(pd.DatetimeIndex(frame.index).date)
    return frame.loc[(days >= window[0]) & (days <= window[1])]


def _contains(result: SavingsResult, truth: float | None) -> bool | None:
    return None if truth is None else bool(result.ci_low <= truth <= result.ci_high)


def _summary(result: SavingsResult, truth: float | None) -> dict[str, Any]:
    out = result.as_properties()
    out["baseline_meets_g14"] = baseline_meets_g14(result)
    if truth is not None:
        out["true_in_interval"] = _contains(result, truth)
        out["error_vs_truth_pct"] = round(100.0 * (result.saved_kwh / truth - 1.0), 2)
    return out


@dataclass(frozen=True, slots=True)
class Verification:
    plan: MVPlan
    result: SavingsResult
    model: TOWTFit | ModalTOWTFit
    weekly: pd.DataFrame
    """Per week: actual_kwh, baseline_kwh (fitted or projected), band_kwh, period."""
    daily: pd.DataFrame
    """Per reporting day: baseline_kwh and actual_kwh over the window (the explorer's M&V series)."""
    true_saved_kwh: float | None
    selected: str = CANDIDATES[0].name
    candidates: Mapping[str, SavingsResult] = field(default_factory=dict[str, SavingsResult])
    """Every candidate baseline's result on the same data, by name (the selected one included)."""
    sensitivity: Mapping[str, SavingsResult] = field(default_factory=dict[str, SavingsResult])
    """Sensitivity variants' results, by name; never recorded."""
    calibration: Calibration | None = None
    """The placebo-calibrated interval and its evidence; None on a Guideline 14 plan."""
    beside: Verification | None = None
    """The same window measured on the building's meter, for a plan on a unit's meter."""
    plan_version: int = 0
    """Version of the frozen plan measured on; 0 when the plan was never frozen in a store."""
    window_days: int = 0
    real: Calibration | None = None
    """The same saving with the interval calibrated on real meters: for scale, never the verdict."""

    @property
    def interval(self) -> tuple[float, float]:
        """The headline interval: calibrated when the plan asks for it, else Guideline 14.

        A calibrated plan whose meter has too few placebo units has none (:attr:`has_interval`);
        this then returns the Guideline 14 interval, which must not be quoted as calibrated.
        """
        if self.calibration is not None:
            return self.calibration.low_kwh, self.calibration.high_kwh
        return self.result.ci_low, self.result.ci_high

    @property
    def has_interval(self) -> bool:
        """False for a calibrated plan without a calibration: too few placebo units for its meter."""
        return self.calibration is not None or self.plan.interval_method != PLACEBO_CONFORMAL

    @property
    def truth_in_interval(self) -> bool | None:
        if self.true_saved_kwh is None or not self.has_interval:
            return None
        low, high = self.interval
        return bool(low <= self.true_saved_kwh <= high)

    def outcome(self, *, simulated: bool) -> dict[str, Any]:
        """The Outcome properties (the ledger contract) for the recorded baseline."""
        if not self.plan.meter_kind:
            msg = f"meter kind of {self.plan.meter!r} is unknown; declare mv.meter_kind in the scenario"
            raise ValueError(msg)
        measurement = Measurement(
            self.plan.meter, MeterKind(self.plan.meter_kind), self.plan.baseline, self.plan.reporting
        )
        return outcome_properties(
            self.result,
            measurement,
            simulated=simulated,
            selected_baseline=self.selected,
            true_saved_kwh=self.true_saved_kwh,
            plan=self.plan if self.plan.interval_method == PLACEBO_CONFORMAL else None,
            plan_version=self.plan_version,
            calibration=self.calibration,
            beside=None if self.beside is None else self.beside.headline(),
            real=self.real,
        )

    def headline(self) -> dict[str, Any]:
        """The figures a report or another meter's Outcome quotes: saving, interval, verdict."""
        decision, reason = (
            calibrated_verdict(self.result, self.calibration)
            if self.plan.interval_method == PLACEBO_CONFORMAL
            else verdict(self.result)
        )
        low, high = self.interval if self.has_interval else (None, None)
        head: dict[str, Any] = {
            "meter": self.plan.meter,
            "saved_kwh": self.result.saved_kwh,
            "saved_pct": self.result.saved_pct,
            "low_kwh": low,
            "high_kwh": high,
            "verdict": str(decision),
            "verdict_reason": reason,
        }
        if self.real is not None:
            head |= {"real_low_kwh": self.real.low_kwh, "real_high_kwh": self.real.high_kwh}
        return head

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
            **_summary(self.result, self.true_saved_kwh),
        }
        if isinstance(self.model, ModalTOWTFit):
            out["modes"] = {k: {"n_params": f.n_params, "bins": f.period} for k, f in self.model.fits.items()}
        if self.true_saved_kwh is not None:
            out["true_saved_kwh"] = round(self.true_saved_kwh, 1)
        out["selected_baseline"] = self.selected
        out["selection_rule"] = "lowest baseline CV(RMSE) with n - p among the declared candidates"
        out["candidates"] = {k: _summary(r, self.true_saved_kwh) for k, r in self.candidates.items()}
        out["sensitivity"] = {k: _summary(r, self.true_saved_kwh) for k, r in self.sensitivity.items()}
        if self.plan.interval_method == PLACEBO_CONFORMAL:
            out["plan"] = {
                **json.loads(self.plan.as_json()),
                "digest": self.plan.digest,
                "version": self.plan_version,
                "window_key": self.plan.window.key,
                "window_days": self.window_days,
                "model": self.plan.model,
                "features": list(self.plan.features),
                "calibration": self.plan.calibration,
            }
            out["headline"] = {k: _round(v) for k, v in self.headline().items()}
            out["self_checks"] = self_checks(self)
            if self.beside is not None:
                out["beside"] = {
                    **{k: _round(v) for k, v in self.beside.headline().items()},
                    "self_checks": self_checks(self.beside),
                }
        if self.plan.meter_kind:
            out["outcome"] = self.outcome(simulated=simulated)
        return out


def _round(value: Any) -> Any:
    return round(value, 1) if isinstance(value, float) else value


def self_checks(v: Verification) -> dict[str, bool | None]:
    """What only a simulation can check: is the estimate where the truth is?

    ``truth_in_interval``: the twin's true saving lies in the headline interval. ``sign``: the
    estimate and the truth have the same sign. ``window``: every reporting hour summed lies in
    the reporting period and the plan's window. ``unit``: the saving is in the meter's own unit
    and its electricity is the thermal saving at the plant factor, not the thermal saving itself.
    """
    o = v.outcome(simulated=True) if v.plan.meter_kind else {}
    elec_ok = None
    if o:
        per = impact(1.0, o["meter_kind"]).kwh_elec_per_kwh
        elec_ok = bool(abs(o["saved_kwh_elec"] - v.result.saved_kwh * per) <= 0.1) and (
            o["meter_kind"] != MeterKind.CHILLED_WATER or (o["unit"] == "kWh_th" and per < 1.0)
        )
    truth = v.true_saved_kwh
    days = pd.DatetimeIndex(pd.to_datetime(v.daily.index)).date if len(v.daily) else np.array([])
    in_period = bool(
        len(days) == 0 or (min(days) >= v.plan.reporting[0] and max(days) <= v.plan.reporting[1])
    )
    return {
        "truth_in_interval": v.truth_in_interval,
        "sign": None if truth is None else bool(np.sign(v.result.saved_kwh) == np.sign(truth)),
        "window": in_period and v.result.n_reporting <= 24 * max(v.window_days, 1),
        "unit": elec_ok,
    }


def _frame(
    series: pd.DataFrame,
    plan: MVPlan,
    window: tuple[dt.date, dt.date],
    candidate: Candidate,
) -> pd.DataFrame:
    return model_frame(_window(series, window), plan.meter, plan.temperature, plan.humidity, candidate)


def _weekly(
    frame: pd.DataFrame, prediction: np.ndarray[Any, np.dtype[np.float64]], evidence: BaselineEvidence | None
) -> pd.DataFrame:
    data = pd.DataFrame(
        {"actual_kwh": frame["load_kwh"].to_numpy(dtype=float), "baseline_kwh": prediction}, index=frame.index
    ).dropna()
    local = pd.DatetimeIndex(data.index)
    weeks = (local.tz_localize(None) if local.tz is not None else local).to_period("W").start_time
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


def _in_window(frame: pd.DataFrame, window: Window, day_types: DayTypes | None) -> pd.DataFrame:
    if not window.hours:
        return frame
    if day_types is None:
        msg = f"the window {window.key!r} needs the calendar's day types"
        raise ValueError(msg)
    index = pd.DatetimeIndex(frame.index)
    return frame.loc[window.mask(index, day_types(index))]


def verify(
    series: pd.DataFrame,
    plan: MVPlan,
    *,
    modes: Callable[[pd.DatetimeIndex], np.ndarray[Any, np.dtype[np.object_]]] | None = None,
    day_types: DayTypes | None = None,
    candidates: Sequence[Candidate] = CANDIDATES[:1],
    counterfactual: pd.DataFrame | None = None,
    true_saved_kwh: float | None = None,
    calibration: Calibration | None = None,
    bounds: Bounds | None = None,
    plan_version: int = 0,
) -> Verification:
    """Measure one plan.

    Every candidate baseline is fitted on every baseline hour (``modes`` is the operating calendar
    the calendar-aware candidates need); the one recorded has the lowest baseline CV(RMSE) among
    the selectable candidates, so the choice uses no reporting-period data and no truth.
    Sensitivity variants (``selectable=False``) are fitted and reported but never recorded. The
    saving is summed over the reporting hours inside the plan's window (``day_types`` gives each
    hour's day type). With ``bounds`` (the placebo quantiles of the plan's twin, role and window)
    the headline interval is calibrated; ``calibration`` carries the evidence to quote with it.
    The truth comes from ``counterfactual`` streams (the same campus with the intervention
    withheld), summed over the same hours, or directly as ``true_saved_kwh``.
    """
    fitted_candidates: dict[
        str, tuple[SavingsResult, TOWTFit | ModalTOWTFit, pd.DataFrame, pd.DataFrame]
    ] = {}
    sensitivity: dict[str, SavingsResult] = {}
    for candidate in candidates:
        driver = driver_stream(plan.temperature, candidate)
        if (
            (candidate.calendar and modes is None)
            or (candidate.humidity and plan.humidity not in series.columns)
            or driver not in series.columns
        ):
            continue
        baseline = _frame(series, plan, plan.baseline, candidate)
        reporting = _in_window(_frame(series, plan, plan.reporting, candidate), plan.window, day_types)
        if candidate.calendar and modes is not None:
            baseline = baseline.assign(mode=modes(pd.DatetimeIndex(baseline.index)))
            reporting = reporting.assign(mode=modes(pd.DatetimeIndex(reporting.index)))
        result, model = verify_savings(
            baseline,
            reporting,
            confidence=plan.confidence,
            periods=MODE_PERIODS,
            method=candidate.method,
            floor=0.0 if candidate.floor else None,
        )
        if candidate.selectable:
            fitted_candidates[candidate.name] = (result, model, baseline, reporting)
        else:
            sensitivity[candidate.name] = result
    if not fitted_candidates:
        msg = "no candidate baseline could be fitted (calendar candidates need modes)"
        raise ValueError(msg)
    selected = min(fitted_candidates, key=lambda k: fitted_candidates[k][0].cv_rmse)
    result, model, baseline, reporting = fitted_candidates[selected]
    rep_idx = pd.DatetimeIndex(reporting.index)
    fitted, projected = model.predict_frame(baseline), model.predict_frame(reporting)
    evidence = BaselineEvidence(result.cv_rmse / 100.0, result.n_baseline, result.n_params, 1, result.rho)
    before = _weekly(baseline, fitted, None).assign(period="baseline")
    after = _weekly(reporting, projected, evidence).assign(period="reporting")
    daily_frame = pd.DataFrame(
        {"baseline_kwh": projected, "actual_kwh": reporting["load_kwh"].to_numpy(dtype=float)}, index=rep_idx
    ).dropna()
    daily = pd.DataFrame(daily_frame.groupby(pd.DatetimeIndex(daily_frame.index).date).sum()).round(2)
    daily.index.name = "day"
    truth = true_saved_kwh
    if counterfactual is not None:
        withheld = _window(counterfactual, plan.reporting)[plan.meter].reindex(rep_idx)
        actual = reporting["load_kwh"]
        valid = np.isfinite(projected) & actual.notna().to_numpy()
        truth = float((withheld.to_numpy(dtype=float) - actual.to_numpy(dtype=float))[valid].sum())
    if bounds is not None:
        interval = calibrated_interval(result.saved_kwh, result.baseline_kwh, bounds)
        calibration = _with_interval(calibration, interval)
    return Verification(
        plan,
        result,
        model,
        pd.concat([before, after]),
        daily,
        truth,
        selected,
        {k: v[0] for k, v in fitted_candidates.items()},
        sensitivity,
        calibration,
        None,
        plan_version,
        len(daily),
    )


def _with_interval(evidence: Calibration | None, interval: CalibratedInterval) -> Calibration:
    base = evidence or Calibration(0.0, 0.0, interval.units, "", None, "")
    return Calibration(
        low_kwh=interval.low_kwh,
        high_kwh=interval.high_kwh,
        units=interval.units,
        group=base.group,
        coverage_pct=base.coverage_pct,
        report=base.report,
    )


def calibration_for(
    plan: MVPlan, scores: Sequence[TwinScore], summary: Mapping[str, Any] | None
) -> tuple[Bounds | None, Calibration | None]:
    """The placebo quantiles a plan's interval uses, and the coverage evidence to quote with them."""
    bounds = twin_bounds(scores, plan.twin, plan.role, plan.calibration_key, leave_out=plan.weather_pair)
    if bounds is None:
        return None, None
    evidence = twin_evidence(summary, plan.twin, plan.role, plan.calibration_key) if summary else None
    return bounds, Calibration(0.0, 0.0, bounds.units, plan.calibration, evidence, PLACEBO_REPORT)


def real_meter_interval(result: SavingsResult, real: Bounds) -> Calibration:
    """A saving's interval with the quantiles calibrated on real meters (BDG2), for scale."""
    i = calibrated_interval(result.saved_kwh, result.baseline_kwh, real)
    report = f"reports/mv/calibration/{REPORT_JSON}"
    return Calibration(i.low_kwh, i.high_kwh, real.units, "BDG2 real meters", None, report)


def measure(
    series: pd.DataFrame,
    plan: MVPlan,
    *,
    scenario: Mapping[str, Any] | None,
    scores: Sequence[TwinScore],
    summary: Mapping[str, Any] | None,
    candidates: Sequence[Candidate] = CANDIDATES,
    counterfactual: pd.DataFrame | None = None,
    true_saved_kwh: float | None = None,
    plan_version: int = 0,
    real: Bounds | None = None,
) -> Verification:
    """Measure a frozen plan with its calibrated interval; a unit's plan also on its building's meter.

    The beside measurement keeps the plan's window, model and interval method and changes only the
    meter (and so the placebo role that calibrates it); it is quoted, never recorded on its own.
    ``real`` (the quantiles calibrated on real meters) puts each saving's real-meter interval beside
    it, for scale. ``scenario`` is the campus scenario, whose academic calendar gives the modes and
    day types; ``None`` for a twin without one (the hotel), whose plans need neither.
    """
    modes: DayTypes | None = None if scenario is None else partial(campus_modes, scenario=scenario)
    day_types: DayTypes | None = None if scenario is None else partial(campus_day_types, scenario=scenario)

    def one(p: MVPlan, chosen: Sequence[Candidate]) -> Verification:
        bounds, evidence = calibration_for(p, scores, summary)
        v = verify(
            series,
            p,
            modes=modes,
            day_types=day_types,
            candidates=chosen,
            counterfactual=counterfactual,
            true_saved_kwh=true_saved_kwh,
            calibration=evidence,
            bounds=bounds,
            plan_version=plan_version,
        )
        return v if real is None else replace(v, real=real_meter_interval(v.result, real))

    main = one(plan, candidates)
    if not plan.building_meter:
        return main
    side = replace(plan, meter=plan.building_meter, role=BUILDING, option="C", building_meter="")
    return replace(main, beside=one(side, [c for c in candidates if c.selectable]))


def minimum_detectable(
    series: pd.DataFrame, plan: MVPlan, scenario: Mapping[str, Any] | None, bounds: Bounds | None
) -> float | None:
    """The smallest saving whose calibrated interval would clear zero, from baseline data alone.

    ``q_hi`` times the cooling the plan's window would hold over the reporting period, taken as the
    baseline period's mean energy per window hour times the reporting period's window hours (the
    reporting calendar is known in advance; no reporting reading is used). A window with hours
    needs the campus ``scenario`` for its day types; a whole-day window needs none.
    """
    if bounds is None or plan.meter not in series.columns:
        return None
    base = _window(series, plan.baseline)
    later = _window(series, plan.reporting)
    base_idx, later_idx = pd.DatetimeIndex(base.index), pd.DatetimeIndex(later.index)

    def types(index: pd.DatetimeIndex) -> np.ndarray[Any, np.dtype[np.object_]]:
        if not plan.window.hours:
            return np.full(len(index), "", dtype=object)
        if scenario is None:
            msg = f"the window {plan.window.key!r} needs the calendar's day types"
            raise ValueError(msg)
        return campus_day_types(index, scenario)

    in_base = plan.window.mask(base_idx, types(base_idx))
    hours = int(plan.window.mask(later_idx, types(later_idx)).sum())
    per_hour = float(np.nanmean(base[plan.meter].to_numpy(dtype=float)[in_base])) if in_base.any() else 0.0
    return max(bounds.high, 0.0) * per_hour * hours


# --- Scoring the twins' placebo units ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PlaceboWindow:
    """A window to score placebo units on: a plan's window laid on its reporting days."""

    window: Window
    reporting: tuple[dt.date, dt.date]

    @property
    def key(self) -> str:
        """The same key as :attr:`MVPlan.calibration_key` of a plan with this window and period."""
        return calibration_key(self.window, self.reporting)

    @classmethod
    def of(cls, plan: MVPlan) -> PlaceboWindow:
        return cls(plan.window, plan.reporting)


EVERY_DAY = PlaceboWindow(Window(), (dt.date(2025, 1, 1), dt.date(2025, 12, 31)))
"""The whole-year window, :data:`barid.mv.calibrate.EVERY_HOUR`."""


@dataclass(frozen=True, slots=True)
class _MeterTask:
    twin: str
    meter: str
    role: str
    pairs: tuple[tuple[int, int], ...]
    frames: Mapping[int, pd.DataFrame]
    """Per weather year: the meter's load, the station's streams and (campus) the mode."""
    masks: Mapping[str, np.ndarray[Any, np.dtype[np.bool_]]]
    candidates: tuple[Candidate, ...]
    temperature: str
    humidity: str


def _score_meter(task: _MeterTask) -> list[TwinScore]:
    """Fit each pair's first year by every candidate, keep the lowest CV(RMSE), score the next year."""
    scores: list[TwinScore] = []
    for fit_year, predict_year in task.pairs:
        best: tuple[float, float, str, TOWTFit | ModalTOWTFit, Candidate] | None = None
        for candidate in task.candidates:
            frame = _placebo_frame(task, fit_year, candidate)
            model = fit_baseline(frame, periods=MODE_PERIODS, floor=0.0 if candidate.floor else None)
            metrics = fit_metrics(frame["load_kwh"], model.predict_frame(frame), n_params=model.n_params)
            if best is None or metrics.cv_rmse_pct < best[0]:
                best = (metrics.cv_rmse_pct, metrics.nmbe_pct, candidate.name, model, candidate)
        if best is None:
            continue
        cv, nmbe, name, model, candidate = best
        scored = _placebo_frame(task, predict_year, candidate)
        predicted = model.predict_frame(scored)
        metered = scored["load_kwh"].to_numpy(dtype=float)
        valid = np.isfinite(predicted) & np.isfinite(metered)
        for key, mask in task.masks.items():
            inside = valid & mask
            scores.append(
                TwinScore(
                    unit=f"{task.meter}:{fit_year}-{predict_year}",
                    twin=task.twin,
                    meter=task.meter,
                    role=task.role,
                    fit_year=fit_year,
                    predict_year=predict_year,
                    window=key,
                    selected=name,
                    cv_rmse=cv,
                    nmbe=nmbe,
                    predicted_kwh=float(predicted[inside].sum()),
                    metered_kwh=float(metered[inside].sum()),
                )
            )
    return scores


def _placebo_frame(task: _MeterTask, year: int, candidate: Candidate) -> pd.DataFrame:
    source = task.frames[year]
    frame = model_frame(source, task.meter, task.temperature, task.humidity, candidate)
    if candidate.calendar:
        frame = frame.assign(mode=source["mode"].to_numpy())
    return frame


def score_twin_placebos(
    folder: Path,
    scenario: Mapping[str, Any],
    windows: Sequence[PlaceboWindow],
    *,
    workers: int = 1,
) -> list[TwinScore]:
    """Score every placebo unit of ``folder`` (``barid twin placebo``) on ``windows``.

    The campus is scored on every window, by its own candidates and calendar; the hotel, which has
    no academic calendar, on the whole-year window only, by :data:`HOTEL_CANDIDATES`. Units are
    read from ``units.csv`` and the long-form series beside it; the simulator is never imported.
    """
    units = pd.read_csv(folder / "units.csv")
    years = sorted({int(y) for y in units["fit_year"]} | {int(y) for y in units["predict_year"]})
    weather = {y: read_series(folder / "weather" / f"{y}.parquet") for y in years}
    station = next(c for c in weather[years[0]].columns if c.endswith(".OAT")).rsplit(".", 1)[0]
    temperature, humidity = f"{station}.OAT", f"{station}.OA_RH"
    tasks: list[_MeterTask] = []
    for twin, rows in units.groupby("twin", sort=True):
        name = str(twin)
        series = {y: read_series(folder / name / f"{y}.parquet") for y in years}
        index = pd.DatetimeIndex(series[years[0]].index)
        campus = name == "campus"
        chosen = list(windows) if campus else [w for w in windows if not w.window.hours]
        types = campus_day_types(index, scenario) if campus else None
        masks = {
            w.key: span_mask(index, w.reporting)
            & (w.window.mask(index, types) if types is not None else np.ones(len(index), dtype=bool))
            for w in chosen
        }
        modes = campus_modes(index, scenario) if campus else None
        for meter, role in sorted(set(zip(rows["meter"].astype(str), rows["role"].astype(str), strict=True))):
            meter_rows = rows.loc[rows["meter"].astype(str) == meter]
            frames: dict[int, pd.DataFrame] = {}
            for y in years:
                frame = weather[y][[temperature, humidity]].assign(**{meter: series[y][meter]})
                frames[y] = frame.assign(mode=modes) if modes is not None else frame
            pairs = tuple(
                sorted(
                    {
                        (int(a), int(b))
                        for a, b in zip(meter_rows["fit_year"], meter_rows["predict_year"], strict=True)
                    }
                )
            )
            tasks.append(
                _MeterTask(
                    name,
                    meter,
                    role,
                    pairs,
                    frames,
                    masks,
                    CANDIDATES if campus else HOTEL_CANDIDATES,
                    temperature,
                    humidity,
                )
            )
    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_score_meter, tasks))
    else:
        results = [_score_meter(t) for t in tasks]
    return [s for batch in results for s in batch]


def _rows(results: Sequence[SavingsResult], truth: float | None, unit: str = "kWh") -> list[str]:
    def cells(fn: Callable[[SavingsResult], str]) -> str:
        return " | ".join(fn(r) for r in results)

    def meets(r: SavingsResult) -> str:
        return "meets" if r.cv_rmse <= HOURLY.cv_rmse_pct and abs(r.nmbe) <= HOURLY.nmbe_pct else "fails"

    rows = [
        f"| Parameters p | {cells(lambda r: str(r.n_params))} |",
        f"| Baseline CV(RMSE), n - p | {cells(lambda r: f'{r.cv_rmse:.1f} % ({meets(r)} G14 hourly)')} |",
        f"| Baseline NMBE, n - p | {cells(lambda r: f'{r.nmbe:.2f} %')} |",
        f"| Adjusted baseline, reporting period | {cells(lambda r: f'{r.baseline_kwh:,.0f} {unit}')} |",
        f"| Actual, reporting period | {cells(lambda r: f'{r.actual_kwh:,.0f} {unit}')} |",
        f"| Avoided energy | {cells(lambda r: f'**{r.saved_kwh:,.0f} {unit} ({r.saved_pct:.1f} %)**')} |",
        f"| 90 % interval | {cells(lambda r: f'{r.ci_low:,.0f} to {r.ci_high:,.0f} {unit}')} |",
        f"| FSU at 68 % (G14 asks < 50 %) | {cells(lambda r: f'{100 * r.fsu_68:.1f} %')} |",
        f"| Residual lag-1 autocorrelation | {cells(lambda r: f'{r.rho:.2f}')} |",
    ]
    if truth is not None:

        def against(r: SavingsResult) -> str:
            inside = "inside" if _contains(r, truth) else "outside"
            return f"{100 * (r.saved_kwh / truth - 1):+.1f} %, truth {inside} the interval"

        rows.append(f"| Error vs true saving | {cells(against)} |")
    return rows


def _impact_section(v: Verification, *, simulated: bool) -> list[str]:
    """The Outcome's verdict and the conversion chain from metered energy to electricity and CO2."""
    o = v.outcome(simulated=simulated)
    r = v.result
    unit = o["unit"]
    chain = impact(1.0, o["meter_kind"])
    per = chain.kwh_elec_per_kwh
    low, high = v.interval

    def span(a: float, b: float, digits: int = 0) -> str:
        return f"{a:,.{digits}f} to {b:,.{digits}f}"

    lo, hi = low * per, high * per
    lines = [
        "",
        "### Verdict and the conversion chain",
        "",
        f"**Verdict: `{o['verdict']}`.** {o['verdict_reason']}",
        "",
        f"| Step | Factor | Saving | {100 * r.confidence:.0f} % interval |",
        "|---|---|---:|---:|",
    ]
    if "plant_kw_per_tr" in o:
        lines.append(
            f"| Plant electricity avoided | {o['plant_kw_per_tr']:.2f} kW/TR, i.e. {per:.4f} kWh per kWh_th "
            f"(1 TR-hour = {KWH_TH_PER_TR_HOUR:.4f} kWh_th) | **{whole_kwh(o['saved_kwh_elec']):,} kWh** | "
            f"{_elec_range(o, lo, hi)} kWh |"
        )
    factor = o["grid_kgco2_per_kwh"]
    lines += [
        f"| Metered saving on `{o['meter']}` | | {r.saved_kwh:,.0f} {unit} | {span(low, high)} {unit} |",
        f"| CO2 avoided | {factor:.4f} kgCO2/kWh | {o['saved_tco2']:,.1f} t | "
        f"{span(lo * factor / 1000.0, hi * factor / 1000.0, 1)} t |",
        "",
        f"Plant electricity: {DEFAULT_FACTORS.plant_source}. Grid CO2: {DEFAULT_FACTORS.grid_source}. "
        "The factors are in `barid.mv.impact`; they are written onto the Outcome, so the agent and the "
        "explorer display these figures and never compute them. The interval column scales the headline "
        "interval by the same factors; the factors' own uncertainty is not included.",
    ]
    if "plant_kw_per_tr" in o:
        lines += [
            "",
            f"`{o['meter']}` meters chilled water, so the saving is thermal energy. Pricing it or turning it "
            f"into CO2 with electricity factors directly would overstate both {1.0 / per:.1f}-fold.",
        ]
    if simulated:
        lines += [
            "",
            "These are simulated savings, so the electricity and CO2 figures are simulated too: they show "
            "the conversion, not a Doha result.",
        ]
    return lines


NO_FLOOR = SENSITIVITY[-1].name


def site_of(plan: MVPlan) -> str:
    """The twin a plan was measured on, as its reports name it (and the stem of their files)."""
    return "hotel" if plan.twin == "hotel" else "campus"


def _uncalibrated_note(vs: Sequence[Verification]) -> list[str]:
    """Say plainly which meters have no calibrated interval, and what that leaves them able to show.

    When the building's meter reads the opposite way to the unit's, say why: it carries the rest of
    the building too, and whatever else changed there over the reporting period.
    """
    lines = [
        line
        for x in vs
        if not x.has_interval
        for line in (
            "",
            f"`{x.plan.meter}` has no calibrated interval: the twin has too few no-fix placebo units of "
            f"its role ({x.plan.role}) for one, so its verdict is inconclusive whatever its estimate. Its "
            "estimate is quoted for comparison, and its real-meter interval shows what a meter of that "
            "size can resolve.",
        )
    ]
    main, beside = vs[0], vs[1] if len(vs) > 1 else None
    if beside is not None and np.sign(beside.result.saved_kwh) != np.sign(main.result.saved_kwh):
        planted = (
            " In the twin that includes the faults planted in the same year."
            if main.plan.twin == "hotel"
            else ""
        )
        lines += [
            "",
            f"`{beside.plan.meter}` reads the other way: it carries the rest of the building as well, and "
            "everything else that changed there over the reporting period, which hides this fix's saving."
            + planted
            + f" The fix is measured where it acts, on `{main.plan.meter}`.",
        ]
    return lines


def _floor_note(v: Verification) -> list[str]:
    """Why every baseline predicts max(model, 0), and what that changed."""
    if v.plan.twin == "hotel":
        return [
            "",
            "Every baseline predicts max(model, 0), with the coefficients fitted by least squares on those "
            "floored predictions: no chilled-water meter reads below zero. The campus reports record why the "
            "floor was added.",
        ]
    lines = [
        "",
        "**Revision: baseline predictions are floored at zero.** The first published version fitted each "
        "TOWT by ordinary least squares. An additive model then predicts negative cooling in the hours when "
        "the hall's cooling is effectively off (cool term evenings, where the hour-of-week intercept plus a "
        "steep temperature segment falls below zero), and its daily baseline went below zero on cool days "
        "in January and February 2025, which no chilled-water meter can read. Every baseline now predicts "
        "max(model, 0), with the coefficients fitted by least squares on those floored predictions, so the "
        "Guideline 14 statistics, the projection and the interval all describe the model as used. Flooring "
        "an ordinary fit after the fact was tried first and rejected because it left the baseline year "
        "biased high. The choice was made on the baseline year alone: the floored fit lowers every "
        "candidate's baseline CV(RMSE).",
    ]
    unfloored = v.sensitivity.get(NO_FLOOR)
    if unfloored is not None:
        lines[-1] += (
            f" Without the floor the recorded model would estimate {unfloored.saved_kwh:,.0f} kWh_th "
            f"(baseline CV(RMSE) {unfloored.cv_rmse:.1f} %) instead of {v.result.saved_kwh:,.0f} "
            f"({v.result.cv_rmse:.1f} %). Its negative hours offset over-prediction elsewhere, so an "
            "earlier result inside the interval owed part of its accuracy to that cancellation."
        )
    return lines


def _sensitivity(v: Verification) -> list[str]:
    truth = v.true_saved_kwh
    known = truth is not None
    campus = (
        "The candidate list was not fixed blind. The humidity candidate was added after the two dry-bulb "
        "candidates overstated the simulated I1 saving: month by month against the twin's truth, the excess "
        "sat in the spring of 2025, which was markedly drier than the spring of 2024 at similar dry-bulb "
        "temperatures. The selection rule never sees the reporting period, but the list did, so a recorded "
        "figure is a demonstration of the method on simulated data, not a validation of it."
    )
    hotel = (
        "The hotel's candidate list is the one its placebo units were scored with; the meter was chosen "
        "because it is the hotel's only meter role with enough placebo units for a calibrated interval. "
        "A recorded figure is a demonstration of the method on simulated data, not a validation of it."
    )
    history = hotel if v.plan.twin == "hotel" else campus
    lines = [
        "",
        "### How far to trust this",
        "",
        history + " Other reasonable ways to bring humidity in give different answers:",
        "",
        "| Baseline | Baseline CV(RMSE) | Avoided energy | 90 % interval |"
        + (" Error vs true saving |" if known else ""),
        "|---|---:|---:|---:|" + ("---:|" if known else ""),
    ]
    for name, r in {v.selected: v.result, **v.sensitivity}.items():
        tag = " (recorded)" if name == v.selected else ""
        row = (
            f"| {name}{tag} | {r.cv_rmse:.1f} % | {r.saved_kwh:,.0f} {_unit(v)} | "
            f"{r.ci_low:,.0f} to {r.ci_high:,.0f} {_unit(v)} |"
        )
        if truth is not None:
            inside = "inside" if _contains(r, truth) else "outside"
            row += f" {100.0 * (r.saved_kwh / truth - 1.0):+.1f} %, truth {inside} |"
        lines.append(row)
    best = min(v.sensitivity.values(), key=lambda r: r.cv_rmse)
    if best.cv_rmse < v.result.cv_rmse:
        lines += [
            "",
            f"A variant fits the baseline year better than the recorded model (CV(RMSE) {best.cv_rmse:.1f} % "
            f"against {v.result.cv_rmse:.1f} %); had it been a candidate, the rule would have chosen it. "
            "Baseline fit alone does not pick the right humidity term.",
        ]
    return lines


def _real_interval(v: Verification, real: Bounds | None) -> str:
    if real is None:
        return "n/a"
    i = calibrated_interval(v.result.saved_kwh, v.result.baseline_kwh, real)
    word = "excludes" if i.low_kwh > 0 or i.high_kwh < 0 else "includes"
    return f"{i.low_kwh:,.0f} to {i.high_kwh:,.0f} ({word} zero)"


def _elec_range(o: Mapping[str, Any], low: float, high: float) -> str:
    """The electricity interval in whole kWh, as the Outcome stores it and the app shows it: its
    ``ci_low_cal_elec`` and ``ci_high_cal_elec`` when it has a calibrated interval, else ``low`` and
    ``high`` at the precision the Outcome keeps (0.1 kWh), each rounded by :func:`whole_kwh`."""
    a = o.get("ci_low_cal_elec", round(low, 1))
    b = o.get("ci_high_cal_elec", round(high, 1))
    return f"{whole_kwh(a):,} to {whole_kwh(b):,}"


def _building_elec(o: Mapping[str, Any]) -> str | None:
    """The whole-building measurement in electricity, as the app shows it: ``web_savings_outcomes``
    converts each whole-building figure the Outcome stores at the Outcome's own ratio
    (``saved_kwh_elec / saved_kwh``) to 0.1 kWh, and the screen rounds that by :func:`whole_kwh`.
    None when the Outcome holds no whole-building measurement."""
    if o.get("whole_building_saved_kwh") is None or not o.get("saved_kwh"):
        return None
    ratio = o["saved_kwh_elec"] / o["saved_kwh"]

    def shown(name: str) -> str:
        return f"{whole_kwh(round(o[name] * ratio, 1)):,}"

    saved = f"**{shown('whole_building_saved_kwh')} kWh**"
    if o.get("whole_building_ci_low_cal") is None or o.get("whole_building_ci_high_cal") is None:
        return f"{saved} (no calibrated interval)"
    return f"{saved} ({shown('whole_building_ci_low_cal')} to {shown('whole_building_ci_high_cal')})"


def _headline_rows(vs: Sequence[Verification], real: Bounds | None) -> list[str]:
    def row(name: str, cell: Callable[[Verification], str]) -> str:
        return f"| {name} | " + " | ".join(cell(x) for x in vs) + " |"

    def elec(x: Verification) -> str:
        if x is not vs[0]:
            return _building_elec(vs[0].outcome(simulated=True)) or own(x)
        return own(x)

    def own(x: Verification) -> str:
        o = x.outcome(simulated=True)
        per = impact(1.0, o["meter_kind"]).kwh_elec_per_kwh
        if not x.has_interval:
            return f"**{whole_kwh(o['saved_kwh_elec']):,} kWh** (no calibrated interval)"
        low, high = x.interval
        return f"**{whole_kwh(o['saved_kwh_elec']):,} kWh** ({_elec_range(o, low * per, high * per)})"

    def truth(x: Verification) -> str:
        if x.true_saved_kwh is None:
            return "n/a"
        if not x.has_interval:
            return f"{x.true_saved_kwh:,.0f}: no interval to hold it"
        return f"{x.true_saved_kwh:,.0f}: {'inside' if x.truth_in_interval else 'outside'} the interval"

    def calibrated(x: Verification) -> str:
        if not x.has_interval:
            return "none: too few placebo units"
        return f"{x.interval[0]:,.0f} to {x.interval[1]:,.0f}"

    units = meter_unit(vs[0].plan.meter_kind) if vs[0].plan.meter_kind else "kWh"
    level = 100 * vs[0].plan.confidence
    return [
        "| | " + " | ".join(f"`{x.plan.meter}` (Option {x.plan.option})" for x in vs) + " |",
        "|---|" + "---:|" * len(vs),
        row("Electricity saved, plant", elec),
        row(f"Cooling saved, {units}", lambda x: f"{x.result.saved_kwh:,.0f}"),
        row("Share of that meter's cooling in the window", lambda x: f"{x.result.saved_pct:.1f} %"),
        row(f"Calibrated {level:.0f} % interval, {units}", calibrated),
        row("Verdict", lambda x: f"`{x.headline()['verdict']}`"),
        row(f"True saving (simulated), {units}", truth),
        row(
            "Baseline CV(RMSE), NMBE (G14: <= 30 %, within 10 %)",
            lambda x: f"{x.result.cv_rmse:.1f} %, {x.result.nmbe:.2f} %",
        ),
        row(
            "Guideline 14 FSU interval (in-year scatter only)",
            lambda x: f"{x.result.ci_low:,.0f} to {x.result.ci_high:,.0f}",
        ),
        row("Same saving, interval calibrated on real meters", lambda x: _real_interval(x, real)),
    ]


def _unit(v: Verification) -> str:
    return meter_unit(v.plan.meter_kind) if v.plan.meter_kind else "kWh"


def _plan_section(v: Verification) -> list[str]:
    p = v.plan
    c = v.calibration
    evidence = (
        "too few placebo units: no calibrated interval"
        if c is None
        else f"{c.units} units; with one weather pair held out it covered "
        + ("an untested share" if c.coverage_pct is None else f"{c.coverage_pct:.1f} %")
        + f" of their zero savings (`{c.report}`)"
    )
    frozen = f"version {v.plan_version}" if v.plan_version else "derived, not frozen in a store"
    beside = f", with `{p.building_meter}` measured beside it on the same window" if p.building_meter else ""
    return [
        "## The plan, fixed before the reporting period",
        "",
        f"Derived from the graph by `{p.rules}` and frozen on the work order at approval ({frozen}; "
        f"digest `{p.digest}`). A different plan is refused unless it is recorded as a new version.",
        "",
        f"- **Meter**: `{p.meter}`, the smallest meter that holds everything the fix touches (IPMVP Option "
        f"{p.option}){beside}.",
        f"- **Periods**: baseline {p.baseline[0]} to {p.baseline[1]}, fitted on every hour; reporting "
        f"{p.reporting[0]} to {p.reporting[1]}.",
        f"- **Window**: {p.window.key}, the day types and hours the fix acts in, from the operating "
        f"schedules in the graph: {v.window_days} days, {v.result.n_reporting} hours.",
        f"- **Model**: {p.model}. Features: {', '.join(p.features)}.",
        f"- **Interval**: `{p.interval_method}`, calibrated on {p.calibration}: {evidence}.",
        "- **Minimum detectable saving**: "
        + ("n/a" if p.mds_kwh is None else f"{p.mds_kwh:,.0f} {meter_unit(p.meter_kind)}")
        + ", from the baseline period alone.",
    ]


def _checks_section(vs: Sequence[Verification]) -> list[str]:
    names = {
        "truth_in_interval": "The true saving lies in the interval",
        "sign": "The estimate has the truth's sign",
        "window": "Every hour summed lies in the reporting period and the window",
        "unit": "Thermal saving in kWh_th, electricity at the plant factor",
    }
    checks = [self_checks(x) for x in vs]

    def mark(value: bool | None) -> str:
        return "n/a" if value is None else ("pass" if value else "**fail**")

    hotel = vs[0].plan.twin == "hotel"
    same_truth = (
        " and for the branch meters the fix acts on; the fix changes only the load of the unit it touches, "
        "so the same truth holds on the unit's meter and on the building's"
        if hotel
        else "; the fix changes only the cooling of the units it touches, and the twin's building meter is "
        "the sum of its units' meters plus a constant communications load, so the same truth holds on "
        "the unit's meter"
    )
    return [
        "## Self-checks against the twin's truth (simulated)",
        "",
        f"Only a simulation knows the true saving: the same {site_of(vs[0].plan)} run with the fix withheld, "
        "without sensor noise. The twin publishes it for the building"
        + (same_truth if len(vs) > 1 else "")
        + ". The fix acts only inside its window, so all of it falls there."
        + (
            " A meter without a calibrated interval has no interval to check the truth against (n/a)."
            if any(not x.has_interval for x in vs)
            else ""
        ),
        "",
        "| Check | " + " | ".join(f"`{x.plan.meter}`" for x in vs) + " |",
        "|---|" + "---|" * len(vs),
        *(f"| {label} | " + " | ".join(mark(c[key]) for c in checks) + " |" for key, label in names.items()),
    ]


def markdown(v: Verification, *, simulated: bool, real: Bounds | None = None) -> str:
    r, plan = v.result, v.plan
    label = "simulated" if simulated else "measured"
    lines = [
        f"# M&V verification of {plan.intervention} ({label})",
        "",
        f"**{plan.title}** on meter `{plan.meter}` ({plan.building}). Generated by `barid mv verify`.",
        "",
    ]
    if simulated:
        lines += [
            f"> Simulated data. The {site_of(plan)}, its loads and this saving come from the Barid twin "
            "driven by real Doha ERA5 weather; they demonstrate the verification method and are not a "
            "measured Doha saving.",
            "",
        ]
    if plan.interval_method == PLACEBO_CONFORMAL:
        vs = [v] if v.beside is None else [v, v.beside]
        lines += [
            "## Result",
            "",
            *_headline_rows(vs, real),
            "",
            *(f"`{x.plan.meter}`: {x.headline()['verdict_reason']}" for x in vs),
            "",
            "The verdict rests on the calibrated interval: the twin's no-fix placebo units of the same meter "
            "role, scored over the same window. The last row applies the interval calibrated on "
            f"{real.units if real else 'the'} real chilled-water meters whose baselines meet Guideline 14 "
            "(BDG2, a whole year, US buildings) to the same saving: what a real building's change between "
            "years would allow. It is for scale only.",
            *_uncalibrated_note(vs),
            "",
            *_plan_section(v),
            "",
            *_checks_section(vs),
            "",
            "## Details of the measurement",
            "",
        ]
    lines += [
        f"The baseline is fitted to {plan.baseline[0]} to {plan.baseline[1]} ({r.n_baseline} hours) with "
        f"`{plan.temperature}` and projected over the reporting window {plan.reporting[0]} to "
        f"{plan.reporting[1]} ({r.n_reporting} hours).",
    ]
    if v.true_saved_kwh is not None:
        lines += [
            "",
            f"**True saving: {v.true_saved_kwh:,.0f} {_unit(v)}** (the twin's counterfactual run with the "
            "intervention "
            "withheld, without sensor noise). Only a simulation can say this; it is what the verification is "
            "checked against.",
        ]
    names = list(v.candidates) or [v.selected]
    results = [v.candidates.get(n, r) for n in names]
    if len(names) > 1 and plan.twin == "hotel":
        lines += [
            "",
            "Each candidate baseline is fitted to the baseline year and the one with the lowest baseline "
            "CV(RMSE) is recorded, so the choice never sees the reporting period or the truth. *Time-of-week "
            "TOWT* is the LBNL model as published (168 hour-of-week bins, piecewise dry-bulb temperature). A "
            "hotel has no academic calendar, so no candidate uses one. Doha's humid months add a latent "
            "cooling load that dry-bulb temperature does not see, so the second candidate adds outdoor "
            "humidity ratio as a covariate. These are the two candidates the hotel's placebo units were "
            f"scored with, declared before this work order existed. **Recorded: {v.selected}.**",
        ]
    elif len(names) > 1:
        modal = next((m for m in [v.model] if isinstance(m, ModalTOWTFit)), None)
        modes = ", ".join(f"`{k}`" for k in modal.fits) if modal else "closed, break and term modes"
        lines += [
            "",
            "Each candidate baseline is fitted to the baseline year and the one with the lowest baseline "
            "CV(RMSE) is recorded, so the choice never sees the reporting period or the truth. *Time-of-week "
            "TOWT* is the LBNL model as published (168 hour-of-week bins, piecewise dry-bulb temperature). A "
            "lecture hall follows the academic calendar more than the week, so *calendar-aware TOWT* fits "
            "one "
            f"TOWT per operating mode ({modes}), each hour's mode taken from the published academic terms, "
            "the "
            "Eid closures and the Qatar public calendar (weekend, public holidays, Ramadan); no timetable, "
            "occupancy count or simulator internals are used. Doha's humid months add a latent cooling load "
            "that dry-bulb temperature does not see, so the third candidate adds outdoor humidity ratio as a "
            f"covariate. **Recorded: {v.selected}.**",
        ]
    lines += _floor_note(v)
    header = " | ".join(f"{n}{' (recorded)' if n == v.selected and len(names) > 1 else ''}" for n in names)
    lines += [
        "",
        f"| Quantity | {header} |",
        "|---|" + "---:|" * len(names),
        *_rows(results, v.true_saved_kwh, _unit(v)),
    ]
    if r.cv_rmse > HOURLY.cv_rmse_pct or abs(r.nmbe) > HOURLY.nmbe_pct:
        lines += [
            "",
            "**The recorded baseline does not meet the Guideline 14 hourly limits** (CV(RMSE) "
            f"{r.cv_rmse:.1f} % "
            f"against {HOURLY.cv_rmse_pct:.0f} %). Under Guideline 14 this saving is not a compliant "
            "whole-building result. The remaining hour-to-hour scatter is not explained by "
            + (
                "the time of week and weather; in the twin the hotel's load also follows its guests and "
                "bookings, which the baseline does not use."
                if plan.twin == "hotel"
                else "calendar and weather; in the twin the hall's load also follows its class timetable, "
                "which the baseline deliberately does not use."
            )
            + " The Outcome records this (`baseline_meets_g14: false`).",
        ]
    if v.true_saved_kwh is not None and v.truth_in_interval is False and baseline_meets_g14(r):
        gap = v.true_saved_kwh - r.saved_kwh
        lines += [
            "",
            f"**The truth lies outside the interval although the baseline meets Guideline 14.** The estimate "
            f"is {abs(gap):,.0f} kWh_th {'below' if gap > 0 else 'above'} the true saving "
            f"({100.0 * (r.saved_kwh / v.true_saved_kwh - 1.0):+.1f} %). The interval covers the baseline "
            "model's scatter, not a bias in how the reporting year differs from the baseline year, so a "
            "compliant baseline still does not guarantee coverage.",
        ]
    if v.plan.meter_kind:
        lines += _impact_section(v, simulated=simulated)
    if v.sensitivity:
        lines += _sensitivity(v)
    lines += [
        "",
        f"![Weekly baseline and actual for {plan.meter}]({site_of(plan)}_{plan.intervention}.svg)",
        "",
        "The Guideline 14 interval uses the fractional-savings-uncertainty formula with the "
        "autocorrelation correction (effective sample size n(1 - rho)/(1 + rho)). It covers the scatter of "
        "the baseline model in the year it was fitted, not a shift between years, and not meter error: an "
        "interval that misses the truth is evidence of bias. The calibrated interval is built to cover the "
        "shift too, and its coverage was tested on placebo units with the same window.",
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
        "Weekly kWh of the measured meter: actual, the TOWT baseline fitted then projected, and the "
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
    svg.legend(left, 44, [("s1", "Actual"), ("s2", f"Baseline: {v.selected}, with 90 % band")], kind="line")
    for tick, ty in zip(ticks, y(np.asarray(ticks)), strict=True):
        svg.line(left, ty, width - right, ty, "grid")
        svg.text(left - 8, ty + 4, f"{tick:,.0f}", cls="muted", size=11, anchor="end")
    svg.line(left, height - bottom, width - right, height - bottom, "axis")
    svg.text(12, top - 8, "kWh / week", cls="muted", size=11)
    rx = x(xs[reporting])
    svg.band(
        list(zip(rx, y(baseline[reporting] + band[reporting]), strict=True)),
        list(zip(rx, y(np.maximum(baseline[reporting] - band[reporting], 0.0)), strict=True)),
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
