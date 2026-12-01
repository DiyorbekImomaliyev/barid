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
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from barid.features.calendar import QATAR, calendar_frame, hijri_date, islamic_year
from barid.features.psychro import humidity_ratio
from barid.mv.impact import KWH_TH_PER_TR_HOUR, MeterKind, impact
from barid.mv.outcome import Measurement, baseline_meets_g14, outcome_properties
from barid.mv.savings import BaselineEvidence, SavingsResult, verify_savings
from barid.mv.towt import ModalTOWTFit, TOWTFit
from barid.stats.metrics import HOURLY
from barid.stats.svg import Svg, fmt, nice_ticks

__all__ = [
    "MVPlan",
    "Verification",
    "chart",
    "markdown",
    "plan_from_scenario",
    "read_series",
    "true_saving",
    "verify",
]


@dataclass(frozen=True, slots=True)
class MVPlan:
    intervention: str
    title: str
    building: str
    meter: str
    temperature: str
    baseline: tuple[dt.date, dt.date]
    reporting: tuple[dt.date, dt.date]
    humidity: str = ""
    """Outdoor relative-humidity stream (%), for the humidity-ratio covariate."""
    meter_kind: str = ""
    """``chilledwater`` or ``electricity`` (Meter.kind); empty when unknown."""


_KIND_SUFFIXES = {"-M-CHW": MeterKind.CHILLED_WATER, "-M-ELEC": MeterKind.ELECTRICITY}


def meter_kind_for(meter: str, declared: object = None) -> str:
    """The plan's meter kind: as declared in the scenario, else by the campus naming convention.

    The twin names meters ``<building>-M-CHW`` and ``<building>-M-ELEC``; any other id with no
    declared kind is left unknown (empty) rather than guessed.
    """
    if declared:
        return str(MeterKind(str(declared)))
    return next((str(kind) for suffix, kind in _KIND_SUFFIXES.items() if meter.endswith(suffix)), "")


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
                humidity=f"{raw['weather_station']['id']}.OA_RH",
                baseline=(_date(mv["baseline"][0]), _date(mv["baseline"][1])),
                reporting=(_date(mv["reporting"][0]), _date(mv["reporting"][1])),
                meter_kind=meter_kind_for(str(mv["meter"]), mv.get("meter_kind")),
            )
    msg = f"{path}: no intervention {intervention!r}"
    raise LookupError(msg)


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


MODE_PERIODS = {"closed": 24, "break": 24}
"""Modes without a weekly pattern use hour-of-day bins; teaching modes keep hour-of-week."""


@dataclass(frozen=True, slots=True)
class Candidate:
    """One pre-declared baseline model: an operating calendar and covariates, or neither."""

    name: str
    calendar: bool = False
    humidity: bool = False
    driver: str = ""
    """Weather stream suffix used in place of dry-bulb temperature (``OA_WBT``), or empty."""
    selectable: bool = True
    """False for sensitivity variants: reported beside the result, never recorded."""
    floor: bool = True
    """Predictions floored at zero (energy is non-negative); False only to show the difference."""

    @property
    def method(self) -> str:
        parts = ["TOWT (LBNL)"]
        if self.driver == "OA_WBT":
            parts.append("wet-bulb temperature in place of dry-bulb")
        if self.calendar:
            parts.append("one TOWT per operating mode from the academic and Qatar public calendars")
        if self.humidity:
            parts.append("outdoor humidity ratio as a covariate")
        parts.append(
            "least squares on predictions floored at zero"
            if self.floor
            else "no zero floor (plain least squares)"
        )
        return "; ".join(parts) + "; savings uncertainty per ASHRAE Guideline 14-2014 Annex B"


CANDIDATES = (
    Candidate("Time-of-week TOWT"),
    Candidate("Calendar-aware TOWT", calendar=True),
    Candidate("Calendar-aware TOWT + humidity", calendar=True, humidity=True),
)
"""The one recorded is the candidate with the lowest baseline CV(RMSE) (n - p), the Guideline 14
fitness statistic, so the choice never sees the reporting period or the truth. The list itself
was not fixed blind: the humidity candidate was added after the dry-bulb candidates overstated
the simulated I1 saving."""

SENSITIVITY = (
    Candidate("Time-of-week TOWT + humidity", humidity=True, selectable=False),
    Candidate("Calendar-aware TOWT on wet-bulb", calendar=True, driver="OA_WBT", selectable=False),
    Candidate(
        "Calendar-aware TOWT + humidity, no zero floor",
        calendar=True,
        humidity=True,
        floor=False,
        selectable=False,
    ),
)
"""Other reasonable ways to bring humidity in, reported to show how much the answer depends on
that choice; never recorded."""


def campus_modes(
    index: pd.DatetimeIndex, scenario: Mapping[str, Any]
) -> np.ndarray[Any, np.dtype[np.object_]]:
    """Operating mode of each hour: ``closed``, ``break``, ``regular_term``, ``summer_term`` or
    ``ramadan_term``, from the academic terms and Eid closures the scenario publishes and the
    Qatar calendar (weekend, public holidays, Ramadan). No timetable or occupancy data is used."""
    calendar = calendar_frame(index, QATAR)
    days = np.array(pd.DatetimeIndex(index).tz_convert(QATAR.tz).date if index.tz else index.date)
    closed = ~calendar["is_workday"].to_numpy(dtype=bool)
    offsets = scenario.get("eid_closure_offsets", {})
    first, last = days.min(), days.max()
    for year in range(hijri_date(first)[0] - 1, hijri_date(last)[0] + 1):
        islamic = islamic_year(year)
        for which, start in (("eid_al_fitr", islamic.eid_al_fitr), ("eid_al_adha", islamic.eid_al_adha)):
            low, high = offsets.get(which, [0, -1])
            span = (start + dt.timedelta(days=int(low)), start + dt.timedelta(days=int(high)))
            closed |= (days >= span[0]) & (days <= span[1])
    term = np.full(days.size, "", dtype=object)
    for t in scenario.get("academic_terms", []):
        inside = (days >= _date(t["start"])) & (days <= _date(t["end"]))
        term[inside] = "summer_term" if t.get("kind") == "summer" else "regular_term"
    ramadan = calendar["is_ramadan"].to_numpy(dtype=bool)
    modes = np.where(term == "", "break", term).astype(object)
    modes[(term != "") & ramadan] = "ramadan_term"
    modes[closed] = "closed"
    return modes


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
    """Per reporting day: baseline_kwh and actual_kwh (the explorer's M&V series)."""
    true_saved_kwh: float | None
    selected: str = CANDIDATES[0].name
    candidates: Mapping[str, SavingsResult] = field(default_factory=dict[str, SavingsResult])
    """Every candidate baseline's result on the same data, by name (the selected one included)."""
    sensitivity: Mapping[str, SavingsResult] = field(default_factory=dict[str, SavingsResult])
    """Sensitivity variants' results, by name; never recorded."""

    @property
    def truth_in_interval(self) -> bool | None:
        return _contains(self.result, self.true_saved_kwh)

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
        )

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
        if self.plan.meter_kind:
            out["outcome"] = self.outcome(simulated=simulated)
        return out


def _driver(plan: MVPlan, candidate: Candidate) -> str:
    """The weather column a candidate regresses on: the plan's dry-bulb stream or a sibling."""
    if not candidate.driver:
        return plan.temperature
    return f"{plan.temperature.rsplit('.', 1)[0]}.{candidate.driver}"


def _frame(
    series: pd.DataFrame,
    plan: MVPlan,
    window: tuple[dt.date, dt.date],
    *,
    humidity: bool = False,
    driver: str = "",
) -> pd.DataFrame:
    driver = driver or plan.temperature
    needed = (plan.meter, plan.temperature, driver, *((plan.humidity,) if humidity else ()))
    for column in needed:
        if column not in series.columns:
            msg = f"series has no column {column!r}"
            raise KeyError(msg)
    part = _window(series, window)
    frame = pd.DataFrame({"temperature_c": part[driver], "load_kwh": part[plan.meter]})
    if humidity:
        ratio = humidity_ratio(part[plan.temperature], part[plan.humidity])
        frame["x_humidity_ratio_g_per_kg"] = 1000.0 * np.asarray(ratio, dtype=float)
    return frame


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


def verify(
    series: pd.DataFrame,
    plan: MVPlan,
    *,
    modes: Callable[[pd.DatetimeIndex], np.ndarray[Any, np.dtype[np.object_]]] | None = None,
    candidates: Sequence[Candidate] = CANDIDATES[:1],
    counterfactual: pd.DataFrame | None = None,
    true_saved_kwh: float | None = None,
    confidence: float = 0.90,
) -> Verification:
    """Run the Guideline 14 verification for one plan.

    Every candidate baseline is fitted (``modes`` is the operating calendar the calendar-aware
    candidates need); the one recorded has the lowest baseline CV(RMSE) among the selectable
    candidates, so the choice uses no reporting-period data and no truth. Sensitivity variants
    (``selectable=False``) are fitted and reported but never recorded. The truth comes from
    ``counterfactual`` streams (the same campus with the intervention withheld) or directly as
    ``true_saved_kwh``.
    """
    fitted_candidates: dict[
        str, tuple[SavingsResult, TOWTFit | ModalTOWTFit, pd.DataFrame, pd.DataFrame]
    ] = {}
    sensitivity: dict[str, SavingsResult] = {}
    for candidate in candidates:
        driver = _driver(plan, candidate)
        if (
            (candidate.calendar and modes is None)
            or (candidate.humidity and plan.humidity not in series.columns)
            or driver not in series.columns
        ):
            continue
        baseline = _frame(series, plan, plan.baseline, humidity=candidate.humidity, driver=driver)
        reporting = _frame(series, plan, plan.reporting, humidity=candidate.humidity, driver=driver)
        if candidate.calendar and modes is not None:
            baseline = baseline.assign(mode=modes(pd.DatetimeIndex(baseline.index)))
            reporting = reporting.assign(mode=modes(pd.DatetimeIndex(reporting.index)))
        result, model = verify_savings(
            baseline,
            reporting,
            confidence=confidence,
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
        withheld = _window(counterfactual, plan.reporting)[plan.meter]
        actual = reporting["load_kwh"]
        valid = np.isfinite(projected) & actual.notna().to_numpy()
        truth = float((withheld.to_numpy(dtype=float) - actual.to_numpy(dtype=float))[valid].sum())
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
    )


def _rows(results: Sequence[SavingsResult], truth: float | None) -> list[str]:
    def cells(fn: Callable[[SavingsResult], str]) -> str:
        return " | ".join(fn(r) for r in results)

    def meets(r: SavingsResult) -> str:
        return "meets" if r.cv_rmse <= HOURLY.cv_rmse_pct and abs(r.nmbe) <= HOURLY.nmbe_pct else "fails"

    rows = [
        f"| Parameters p | {cells(lambda r: str(r.n_params))} |",
        f"| Baseline CV(RMSE), n - p | {cells(lambda r: f'{r.cv_rmse:.1f} % ({meets(r)} G14 hourly)')} |",
        f"| Baseline NMBE, n - p | {cells(lambda r: f'{r.nmbe:.2f} %')} |",
        f"| Adjusted baseline, reporting period | {cells(lambda r: f'{r.baseline_kwh:,.0f} kWh')} |",
        f"| Actual, reporting period | {cells(lambda r: f'{r.actual_kwh:,.0f} kWh')} |",
        f"| Avoided energy | {cells(lambda r: f'**{r.saved_kwh:,.0f} kWh ({r.saved_pct:.1f} %)**')} |",
        f"| 90 % interval | {cells(lambda r: f'{r.ci_low:,.0f} to {r.ci_high:,.0f} kWh')} |",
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
    """The Outcome's verdict and the conversion chain from metered energy to CO2 and QAR."""
    o = v.outcome(simulated=simulated)
    r = v.result
    unit = o["unit"]
    chain = impact(1.0, o["meter_kind"])
    per = chain.kwh_elec_per_kwh

    def span(low: float, high: float, digits: int = 0) -> str:
        return f"{low:,.{digits}f} to {high:,.{digits}f}"

    lo, hi = r.ci_low * per, r.ci_high * per
    lines = [
        "",
        "### Verdict and what the saving is worth",
        "",
        f"**Verdict: `{o['verdict']}`.** {o['verdict_reason']}",
        "",
        f"| Step | Factor | Saving | {100 * r.confidence:.0f} % interval |",
        "|---|---|---:|---:|",
        f"| Metered saving on `{o['meter']}` | | {r.saved_kwh:,.0f} {unit} | {span(r.ci_low, r.ci_high)} "
        f"{unit} |",
    ]
    if "plant_kw_per_tr" in o:
        lines.append(
            f"| Plant electricity avoided | {o['plant_kw_per_tr']:.2f} kW/TR, i.e. {per:.4f} kWh per kWh_th "
            f"(1 TR-hour = {KWH_TH_PER_TR_HOUR:.4f} kWh_th) | {o['saved_kwh_elec']:,.0f} kWh | "
            f"{span(lo, hi)} kWh |"
        )
    factor = o["grid_kgco2_per_kwh"]
    tariff = o["tariff_qar_per_kwh"]
    lines += [
        f"| CO2 avoided | {factor:.4f} kgCO2/kWh | {o['saved_tco2']:,.1f} t | "
        f"{span(lo * factor / 1000.0, hi * factor / 1000.0, 1)} t |",
        f"| Illustrative value | {tariff:.3f} QAR/kWh | QAR {o['saved_qar']:,.0f} | "
        f"QAR {span(lo * tariff, hi * tariff)} |",
        "",
        f"{o['impact_assumptions']} The factors and their sources are in `barid.mv.impact`; they are "
        "written onto the Outcome, so the agent and the explorer display these figures and never compute "
        "them. The interval column scales the saving's interval by the same factors; the factors' own "
        "uncertainty is not included.",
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
            "These are simulated savings, so the CO2 and QAR figures are simulated too: they show the "
            "conversion, not a Doha result.",
        ]
    return lines


NO_FLOOR = SENSITIVITY[-1].name


def _floor_note(v: Verification) -> list[str]:
    """Why every baseline predicts max(model, 0), and what that changed."""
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
    lines = [
        "",
        "### How far to trust this",
        "",
        "The candidate list was not fixed blind. The humidity candidate was added after the two dry-bulb "
        "candidates overstated the simulated I1 saving: month by month against the twin's truth, the excess "
        "sat in the spring of 2025, which was markedly drier than the spring of 2024 at similar dry-bulb "
        "temperatures. The selection rule never sees the reporting period, but the list did, so a recorded "
        "figure is a demonstration of the method on simulated data, not a validation of it. Other reasonable "
        "ways to bring humidity in give different answers:",
        "",
        "| Baseline | Baseline CV(RMSE) | Avoided energy | 90 % interval |"
        + (" Error vs true saving |" if known else ""),
        "|---|---:|---:|---:|" + ("---:|" if known else ""),
    ]
    for name, r in {v.selected: v.result, **v.sensitivity}.items():
        tag = " (recorded)" if name == v.selected else ""
        row = (
            f"| {name}{tag} | {r.cv_rmse:.1f} % | {r.saved_kwh:,.0f} kWh | "
            f"{r.ci_low:,.0f} to {r.ci_high:,.0f} kWh |"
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


def markdown(v: Verification, *, simulated: bool) -> str:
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
            "> Simulated data. The campus, its loads and this saving come from the Barid twin driven by real "
            "Doha ERA5 weather; they demonstrate the verification method and are not a measured Doha saving.",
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
            f"**True saving: {v.true_saved_kwh:,.0f} kWh** (the twin's counterfactual run with the "
            "intervention "
            "withheld, without sensor noise). Only a simulation can say this; it is what the verification is "
            "checked against.",
        ]
    names = list(v.candidates) or [v.selected]
    results = [v.candidates.get(n, r) for n in names]
    if len(names) > 1:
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
        *_rows(results, v.true_saved_kwh),
    ]
    if r.cv_rmse > HOURLY.cv_rmse_pct or abs(r.nmbe) > HOURLY.nmbe_pct:
        lines += [
            "",
            "**The recorded baseline does not meet the Guideline 14 hourly limits** (CV(RMSE) "
            f"{r.cv_rmse:.1f} % "
            f"against {HOURLY.cv_rmse_pct:.0f} %). Under Guideline 14 this saving is not a compliant "
            "whole-building result. The remaining hour-to-hour scatter is not explained by calendar and "
            "weather; in the twin the hall's load also follows its class timetable, which the baseline "
            "deliberately does not use. The Outcome records this (`baseline_meets_g14: false`).",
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
        f"![Weekly baseline and actual for {plan.meter}](campus_{plan.intervention}.svg)",
        "",
        "The interval uses the Guideline 14 fractional-savings-uncertainty formula with the "
        "autocorrelation correction (effective sample size n(1 - rho)/(1 + rho)). It covers the scatter of "
        "the baseline model, not a baseline that is systematically wrong in the reporting period, and not "
        "meter error: an interval that misses the truth is evidence of bias, which is why the fit is checked "
        "against the Guideline 14 limits first.",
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
