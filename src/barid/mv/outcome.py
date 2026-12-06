"""Record a verified saving in the judgment ledger.

The Outcome node closes the loop from an agent's judgment to reality,
``(Intervention)-[:VERIFIED_BY]->(Outcome)-[:MEASURED_ON]->(Meter)``, so it carries the whole
evidence trail. Its properties are a contract, :data:`OUTCOME_CONTRACT`: every name, meaning
and unit is listed there, and :func:`check_outcome` refuses anything else, so the agent and
the web views (which only display these values, never compute them) can rely on it.
``simulated`` is mandatory, so a number from the simulated Doha campus can never be read
later as a metered one. Queries reach the meter through ``MEASURED_ON``; the ``meter``
property repeats its id for display only.

A plan frozen with the placebo-calibrated interval (``interval_method: placebo_conformal``,
:func:`calibrated_verdict`) has one rule: ``verified`` only when the calibrated interval excludes
zero and the baseline meets the Guideline 14 hourly limits; ``increased`` when the whole
calibrated interval is below zero on such a baseline; otherwise ``inconclusive``, with the reason.
:func:`check_outcome` refuses an Outcome that says otherwise, so nothing is rounded up.

Verdict rules of the Guideline 14 interval (:func:`verdict`, plans written before calibration),
applied in order:

``increased``
    The whole interval is below zero: energy use rose beyond the baseline's uncertainty.
``inconclusive``
    The interval includes zero: the saving is not distinguishable from the baseline's scatter.
``verified_not_g14_compliant``
    The interval excludes zero, but the baseline fails the ASHRAE Guideline 14 hourly limits
    (CV(RMSE) <= 30 %, |NMBE| <= 10 %) or the fractional savings uncertainty at 68 % is not
    below 50 %. The saving is real by this model's own uncertainty, but not a compliant result.
``verified``
    The interval excludes zero and the baseline meets every Guideline 14 test above.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any

import relate

from barid.mv.impact import DEFAULT_FACTORS, ImpactFactors, MeterKind, impact, meter_unit
from barid.mv.plan import PLACEBO_CONFORMAL, MVPlan
from barid.mv.savings import SavingsResult
from barid.schema import Label, Rel
from barid.stats.metrics import HOURLY

__all__ = [
    "OUTCOME_CONTRACT",
    "Calibration",
    "Measurement",
    "OutcomeField",
    "Verdict",
    "baseline_meets_g14",
    "calibrated_verdict",
    "check_outcome",
    "outcome_properties",
    "record_outcome",
    "verdict",
]


class Verdict(StrEnum):
    """Short machine verdict on an Outcome; the rules are in the module docstring."""

    VERIFIED = "verified"
    VERIFIED_NOT_G14_COMPLIANT = "verified_not_g14_compliant"
    INCONCLUSIVE = "inconclusive"
    INCREASED = "increased"


@dataclass(frozen=True, slots=True)
class OutcomeField:
    meaning: str
    unit: str = ""
    """Unit, or empty for text, flags and counts. ``<unit>`` means the value of ``unit``."""
    optional: bool = False


_F = OutcomeField
OUTCOME_CONTRACT: Mapping[str, OutcomeField] = MappingProxyType(
    {
        # identity and provenance
        "id": _F("Outcome id, '<intervention id>-outcome'."),
        "primary_label": _F(
            "The node's label, 'Outcome', stamped with the store (barid.schema.labels); kept on rewrite.",
            "",
            True,
        ),
        "simulated": _F(
            "True when the data are simulated (the Doha campus twin); show it beside every number."
        ),
        "method": _F("Baseline model and uncertainty method, in words."),
        "selected_baseline": _F(
            "Name of the baseline model recorded, e.g. 'Calendar-aware TOWT + humidity'."
        ),
        "meter": _F(
            "Id of the Meter the saving is measured on, for display; queries follow MEASURED_ON to it."
        ),
        "meter_kind": _F("'chilledwater' (thermal energy) or 'electricity', as Meter.kind."),
        "unit": _F("Unit of every <unit> field: 'kWh_th' for chilled water, 'kWh' for electricity."),
        "baseline_start": _F("First day of the baseline period, ISO date, inclusive."),
        "baseline_end": _F("Last day of the baseline period, ISO date, inclusive."),
        "reporting_start": _F("First day of the reporting period, ISO date, inclusive."),
        "reporting_end": _F("Last day of the reporting period, ISO date, inclusive."),
        # the saving
        "saved_kwh": _F("Avoided energy over the reporting period: baseline_kwh - actual_kwh.", "<unit>"),
        "saved_pct": _F(
            "saved_kwh as a share of baseline_kwh: the share of that meter's energy over the window.", "%"
        ),
        "baseline_kwh": _F("Adjusted baseline: the model projected over the reporting period.", "<unit>"),
        "actual_kwh": _F("Metered energy over the same reporting hours.", "<unit>"),
        "ci_low": _F("Lower bound of saved_kwh's interval at `confidence`.", "<unit>"),
        "ci_high": _F("Upper bound of saved_kwh's interval at `confidence`.", "<unit>"),
        "confidence": _F("Confidence level of ci_low and ci_high, e.g. 0.9.", "fraction"),
        # the frozen M&V plan and the calibrated interval
        "option": _F(
            "IPMVP option of the frozen plan: 'B' (the unit's meter) or 'C' (whole building).", "", True
        ),
        "window": _F(
            "Day types and hours the saving is summed over, e.g. 'break 07:00-15:00'; 'every hour'.", "", True
        ),
        "interval_method": _F(
            "How the headline interval was made: 'g14_fsu' (ci_low, ci_high) or 'placebo_conformal' "
            "(ci_low_cal, ci_high_cal).",
            "",
            True,
        ),
        "ci_low_cal": _F("Lower bound of the placebo-calibrated interval at `confidence`.", "<unit>", True),
        "ci_high_cal": _F("Upper bound of the placebo-calibrated interval at `confidence`.", "<unit>", True),
        "n_calibration": _F("Placebo units the calibrated interval was fitted on.", "", True),
        "ci_low_cal_elec": _F("ci_low_cal as plant (or metered) electricity.", "kWh", True),
        "ci_high_cal_elec": _F("ci_high_cal as plant (or metered) electricity.", "kWh", True),
        "calibration_set": _F("The placebo units it rests on: twin, meter role and window.", "", True),
        "calibration_coverage_pct": _F(
            "Coverage of that set's interval, one weather pair held out at a time (target 90 +/- 5).",
            "%",
            True,
        ),
        "calibration_report": _F("The report holding that coverage evidence.", "", True),
        "plan_version": _F(
            "Version of the frozen plan measured on (Intervention.mv_plan_version).", "", True
        ),
        "plan_digest": _F("Digest of that plan (Intervention.mv_plan_digest).", "", True),
        # the same window on the building's meter, beside a unit's (Option B) result
        "whole_building_meter": _F("The building's meter, measured beside on the same window.", "", True),
        "whole_building_saved_kwh": _F("Avoided energy on the building's meter.", "<unit>", True),
        "whole_building_saved_pct": _F("That saving as a share of the building's energy.", "%", True),
        "whole_building_ci_low_cal": _F("Lower bound of its calibrated interval.", "<unit>", True),
        "whole_building_ci_high_cal": _F("Upper bound of its calibrated interval.", "<unit>", True),
        "whole_building_verdict": _F("Its verdict, by the same rule.", "", True),
        "whole_building_verdict_reason": _F("Why, in one sentence.", "", True),
        # the same saving with the interval calibrated on real meters, for scale (never the verdict)
        "ci_low_real": _F("Lower bound with the interval calibrated on real meters (BDG2).", "<unit>", True),
        "ci_high_real": _F("Upper bound with the interval calibrated on real meters (BDG2).", "<unit>", True),
        "real_includes_zero": _F(
            "That interval includes zero: on real meters this saving cannot be told from a normal year.",
            "",
            True,
        ),
        "n_real_calibration": _F("Real meters that interval rests on.", "", True),
        "real_calibration_report": _F("The report holding the real-meter calibration.", "", True),
        "whole_building_ci_low_real": _F("Lower bound of its real-meter interval.", "<unit>", True),
        "whole_building_ci_high_real": _F("Upper bound of its real-meter interval.", "<unit>", True),
        "whole_building_real_includes_zero": _F("Its real-meter interval includes zero.", "", True),
        # baseline fitness (ASHRAE Guideline 14)
        "cv_rmse": _F("Baseline CV(RMSE), in-sample with n - p.", "%"),
        "nmbe": _F("Baseline NMBE, in-sample with n - p.", "%"),
        "r2": _F("Baseline coefficient of determination.", "fraction"),
        "n_baseline": _F("Baseline hours used.", "h"),
        "n_reporting": _F("Reporting hours used.", "h"),
        "n_params": _F("Baseline model parameters p."),
        "rho": _F("Lag-1 autocorrelation of baseline residuals."),
        "fsu": _F("Fractional savings uncertainty at `confidence`.", "fraction"),
        "fsu_68": _F("Fractional savings uncertainty at 68 % (Guideline 14 asks below 0.5).", "fraction"),
        "meets_g14_fsu": _F("fsu_68 < 0.5."),
        "baseline_meets_g14": _F(
            "Baseline within the Guideline 14 hourly limits: cv_rmse <= 30, |nmbe| <= 10."
        ),
        # verdict
        "verdict": _F("One of 'verified', 'verified_not_g14_compliant', 'inconclusive', 'increased'."),
        "verdict_reason": _F("One sentence saying why the verdict was given."),
        # truth, known only in a simulation
        "true_saved_kwh": _F(
            "True saving from the twin's counterfactual run; simulations only.", "<unit>", True
        ),
        "true_in_interval": _F(
            "true_saved_kwh lies within the headline interval (ci_low_cal, ci_high_cal when calibrated, else "
            "ci_low, ci_high); simulations only.",
            "",
            True,
        ),
        # impact (barid.mv.impact; factors and sources in impact_assumptions)
        "plant_kw_per_tr": _F(
            "Cooling-plant electricity per ton of refrigeration; chilled water only.", "kW/TR", True
        ),
        "saved_kwh_elec": _F(
            "Plant (or metered) electricity avoided; equals saved_kwh for electricity.", "kWh"
        ),
        "grid_kgco2_per_kwh": _F("Grid CO2 intensity used.", "kgCO2/kWh"),
        "saved_tco2": _F("CO2 avoided: saved_kwh_elec x grid_kgco2_per_kwh / 1000.", "tCO2"),
        "tariff_qar_per_kwh": _F("Illustrative electricity price used.", "QAR/kWh"),
        "impact_assumptions": _F("The conversion chain in words, with its sources."),
    }
)
"""Every Outcome property, its meaning and unit. Nothing else is written to an Outcome."""


@dataclass(frozen=True, slots=True)
class Measurement:
    """What was measured, where and when: the context a SavingsResult needs to become an Outcome."""

    meter: str
    kind: MeterKind
    baseline: tuple[dt.date, dt.date]
    reporting: tuple[dt.date, dt.date]


@dataclass(frozen=True, slots=True)
class Calibration:
    """A saving's placebo-calibrated interval and the evidence it rests on."""

    low_kwh: float
    high_kwh: float
    units: int
    group: str
    """The calibration set: twin, meter role and window."""
    coverage_pct: float | None
    """Its coverage with one weather pair held out; None when it could not be tested."""
    report: str


def baseline_meets_g14(result: SavingsResult) -> bool:
    """The baseline is within the Guideline 14 hourly CV(RMSE) and NMBE limits."""
    return bool(result.cv_rmse <= HOURLY.cv_rmse_pct and abs(result.nmbe) <= HOURLY.nmbe_pct)


def verdict(result: SavingsResult) -> tuple[Verdict, str]:
    """The machine verdict and its one-sentence reason (rules in the module docstring)."""
    level = f"{100 * result.confidence:.0f} %"
    if result.ci_high < 0:
        return Verdict.INCREASED, f"The whole {level} interval is below zero: energy use rose."
    if result.ci_low <= 0:
        return Verdict.INCONCLUSIVE, f"The {level} interval includes zero."
    failures = []
    if result.cv_rmse > HOURLY.cv_rmse_pct:
        failures.append(f"baseline CV(RMSE) {result.cv_rmse:.1f} % exceeds {HOURLY.cv_rmse_pct:.0f} %")
    if abs(result.nmbe) > HOURLY.nmbe_pct:
        failures.append(f"baseline |NMBE| {abs(result.nmbe):.1f} % exceeds {HOURLY.nmbe_pct:.0f} %")
    if not result.meets_g14_fsu:
        failures.append(f"FSU at 68 % is {100 * result.fsu_68:.0f} %, not below 50 %")
    if failures:
        return (
            Verdict.VERIFIED_NOT_G14_COMPLIANT,
            f"The {level} interval excludes zero, but " + " and ".join(failures) + " (Guideline 14 hourly).",
        )
    return Verdict.VERIFIED, f"The {level} interval excludes zero and the baseline meets Guideline 14."


def calibrated_verdict(result: SavingsResult, calibration: Calibration | None) -> tuple[Verdict, str]:
    """The verdict of a plan frozen with the calibrated interval (rule in the module docstring)."""
    level = f"{100 * result.confidence:.0f} %"
    if calibration is None:
        return (
            Verdict.INCONCLUSIVE,
            "No calibrated interval: too few placebo units for this meter and window.",
        )
    g14 = baseline_meets_g14(result)
    failure = (
        ""
        if g14
        else f"the baseline fails Guideline 14 (CV(RMSE) {result.cv_rmse:.1f} %, NMBE {result.nmbe:.1f} %)"
    )
    if calibration.low_kwh <= 0 <= calibration.high_kwh:
        reason = f"The {level} calibrated interval includes zero" + (f", and {failure}." if failure else ".")
        return Verdict.INCONCLUSIVE, reason
    if not g14:
        return Verdict.INCONCLUSIVE, f"The {level} calibrated interval excludes zero, but {failure}."
    if calibration.high_kwh < 0:
        return Verdict.INCREASED, f"The whole {level} calibrated interval is below zero: energy use rose."
    return (
        Verdict.VERIFIED,
        f"The {level} calibrated interval excludes zero and the baseline meets Guideline 14.",
    )


def _calibrated(
    plan: MVPlan, plan_version: int, calibration: Calibration | None, kind: MeterKind
) -> dict[str, Any]:
    props: dict[str, Any] = {
        "option": plan.option,
        "window": plan.window.key,
        "interval_method": plan.interval_method,
        "plan_version": plan_version,
        "plan_digest": plan.digest,
        "calibration_set": plan.calibration,
    }
    if calibration is not None:
        per = impact(1.0, kind).kwh_elec_per_kwh
        props |= {
            "ci_low_cal": round(calibration.low_kwh, 1),
            "ci_high_cal": round(calibration.high_kwh, 1),
            "ci_low_cal_elec": round(calibration.low_kwh * per, 1),
            "ci_high_cal_elec": round(calibration.high_kwh * per, 1),
            "n_calibration": calibration.units,
            "calibration_report": calibration.report,
        }
        if calibration.coverage_pct is not None:
            props["calibration_coverage_pct"] = calibration.coverage_pct
    return props


def outcome_properties(
    result: SavingsResult,
    measurement: Measurement,
    *,
    simulated: bool,
    selected_baseline: str,
    true_saved_kwh: float | None = None,
    factors: ImpactFactors = DEFAULT_FACTORS,
    plan: MVPlan | None = None,
    plan_version: int = 0,
    calibration: Calibration | None = None,
    beside: Mapping[str, Any] | None = None,
    real: Calibration | None = None,
) -> dict[str, Any]:
    """Every Outcome property for one measured saving, checked against the contract.

    With ``plan`` (a plan frozen with the calibrated interval) the verdict is
    :func:`calibrated_verdict` and the Outcome carries the plan, the calibrated interval with its
    evidence, and ``beside``: the same window on the building's meter. ``real`` is the same saving
    with the interval calibrated on real meters, quoted for scale and never used for the verdict.
    """
    props = result.as_properties()
    decision, reason = verdict(result) if plan is None else calibrated_verdict(result, calibration)
    props |= {
        "simulated": simulated,
        "selected_baseline": selected_baseline,
        "meter": measurement.meter,
        "meter_kind": str(measurement.kind),
        "unit": meter_unit(measurement.kind),
        "baseline_start": measurement.baseline[0].isoformat(),
        "baseline_end": measurement.baseline[1].isoformat(),
        "reporting_start": measurement.reporting[0].isoformat(),
        "reporting_end": measurement.reporting[1].isoformat(),
        "baseline_meets_g14": baseline_meets_g14(result),
        "verdict": str(decision),
        "verdict_reason": reason,
        **impact(result.saved_kwh, measurement.kind, factors).as_properties(),
    }
    low, high = result.ci_low, result.ci_high
    if plan is not None:
        props |= _calibrated(plan, plan_version, calibration, measurement.kind)
        if calibration is not None:
            low, high = calibration.low_kwh, calibration.high_kwh
    if beside is not None:
        props |= {
            "whole_building_meter": beside["meter"],
            "whole_building_saved_kwh": round(beside["saved_kwh"], 1),
            "whole_building_saved_pct": round(beside["saved_pct"], 2),
            "whole_building_verdict": beside["verdict"],
            "whole_building_verdict_reason": beside["verdict_reason"],
        }
        # A building meter with too few placebo units has no calibrated interval: none is written.
        if beside["low_kwh"] is not None and beside["high_kwh"] is not None:
            props |= {
                "whole_building_ci_low_cal": round(beside["low_kwh"], 1),
                "whole_building_ci_high_cal": round(beside["high_kwh"], 1),
            }
        if "real_low_kwh" in beside:
            props |= {
                "whole_building_ci_low_real": round(beside["real_low_kwh"], 1),
                "whole_building_ci_high_real": round(beside["real_high_kwh"], 1),
                "whole_building_real_includes_zero": beside["real_low_kwh"] <= 0 <= beside["real_high_kwh"],
            }
    if real is not None:
        props |= {
            "ci_low_real": round(real.low_kwh, 1),
            "ci_high_real": round(real.high_kwh, 1),
            "real_includes_zero": real.low_kwh <= 0 <= real.high_kwh,
            "n_real_calibration": real.units,
            "real_calibration_report": real.report,
        }
    if true_saved_kwh is not None:
        props["true_saved_kwh"] = round(true_saved_kwh, 1)
        props["true_in_interval"] = bool(low <= true_saved_kwh <= high)
    check_outcome(props)
    return props


def check_outcome(props: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` unless ``props`` follow :data:`OUTCOME_CONTRACT` (``id`` aside)."""
    unknown = sorted(set(props) - set(OUTCOME_CONTRACT))
    missing = sorted(
        name for name, f in OUTCOME_CONTRACT.items() if name != "id" and not f.optional and name not in props
    )
    problems = [f"unknown {unknown}"] if unknown else []
    problems += [f"missing {missing}"] if missing else []
    if "verdict" in props and props["verdict"] not in set(Verdict):
        problems.append(f"verdict {props['verdict']!r} is not one of {[str(v) for v in Verdict]}")
    if "meter_kind" in props and props["meter_kind"] not in set(MeterKind):
        problems.append(f"meter_kind {props['meter_kind']!r} is not one of {[str(k) for k in MeterKind]}")
    elif "meter_kind" in props and props.get("unit") != meter_unit(props["meter_kind"]):
        problems.append(f"unit {props.get('unit')!r} does not match meter_kind {props['meter_kind']!r}")
    if props.get("meter_kind") == MeterKind.CHILLED_WATER and "plant_kw_per_tr" not in props:
        problems.append("a chilled-water saving needs plant_kw_per_tr (thermal energy is not electricity)")
    if props.get("interval_method") == PLACEBO_CONFORMAL and props.get("verdict") == Verdict.VERIFIED:
        low = props.get("ci_low_cal")
        if low is None or low <= 0 or props.get("baseline_meets_g14") is not True:
            problems.append("'verified' needs a calibrated interval above zero and a Guideline 14 baseline")
    if problems:
        msg = "Outcome breaks its contract: " + "; ".join(problems)
        raise ValueError(msg)


_RECORD = (
    f"MATCH (i:{Label.INTERVENTION} {{id: $intervention}}) "
    f"MERGE (o:{Label.OUTCOME} {{id: $outcome}}) "
    "WITH i, o, o.primary_label AS stamped "
    "SET o = $props, o.id = $outcome, o.primary_label = stamped "
    f"MERGE (i)-[:{Rel.VERIFIED_BY}]->(o) "
    "WITH o "
    f"OPTIONAL MATCH (o)-[moved:{Rel.MEASURED_ON}]->(other:{Label.METER}) WHERE other.id <> $meter "
    "DELETE moved "
    "WITH DISTINCT o "
    f"OPTIONAL MATCH (m:{Label.METER} {{id: $meter}}) "
    f"FOREACH (meter IN CASE WHEN m IS NULL THEN [] ELSE [m] END | MERGE (o)-[:{Rel.MEASURED_ON}]->(meter)) "
    "RETURN o.id AS id"
)


def record_outcome(
    db: relate.Connection,
    intervention_id: str,
    props: Mapping[str, Any],
    *,
    outcome_id: str | None = None,
) -> str:
    """Write (or replace) the Outcome of ``intervention_id``. Idempotent; returns the Outcome id.

    ``props`` come from :func:`outcome_properties` and are checked against the contract
    again here. Raises ``LookupError`` when the intervention is not in the store: an outcome
    without the intervention it verifies would be an orphan claim. The outcome is linked
    ``MEASURED_ON`` its meter when the store holds that meter (a re-recording on another meter
    moves the link); the ``outcome_measured_on`` check proves every stored outcome has one.
    A rewrite keeps the labelling :func:`barid.schema.stamp_labels` gave the node.
    """
    check_outcome(props)
    target = outcome_id or f"{intervention_id}-outcome"
    params = {
        "intervention": intervention_id,
        "outcome": target,
        "meter": props["meter"],
        "props": dict(props),
    }
    rows = db.execute(_RECORD, params).fetchall()
    if not rows:
        msg = f"intervention {intervention_id!r} not found; create it before recording its outcome"
        raise LookupError(msg)
    return str(rows[0]["id"])
