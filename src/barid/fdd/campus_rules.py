"""Rules v2: zones judged against the weather, and the energy balance at an ETS.

A weather-aware run (``WeatherThresholds.aware``) gives a zone binding the site's outdoor-air
temperature and wet-bulb (columns ``oat`` and ``oa_wbt``) with their design values: the 99.6th
percentile of each over the first year of weather data, the 0.4 % cooling design condition
ASHRAE's climatic data uses. A hot, humid hour is then not a fault by itself: a zone running
warm in an hour beyond the design condition is not judged, because the plant is not sized to
hold its set point then. Without weather the rule judges every hour. The cold-side zone rules
are not gated: a zone the cooling holds below its set point is overcooled whatever the weather.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

from barid.fdd.config import FddConfig
from barid.fdd.context import local_index
from barid.fdd.episodes import FaultCase
from barid.fdd.modes import minutes_in_state
from barid.fdd.spec import Diagnosis, RuleInput, RuleSpec, Verdict, verdict
from barid.schema import Label

__all__ = ["CAMPUS_V2_RULES", "WATER_KJ_PER_L_K", "beyond_design"]

WATER_KJ_PER_L_K = 4.19
"""Heat carried by a litre of chilled water per kelvin (kJ), at chilled-water temperatures."""


def _weather_on(inp: RuleInput) -> bool:
    return inp.config.weather.aware and inp.get("oat") is not None


def beyond_design(inp: RuleInput) -> pd.Series:
    """Hours hotter or more humid than the site's design condition (never, without weather)."""
    out = pd.Series(False, index=inp.frame.index)
    if not _weather_on(inp):
        return out
    for role, key in (("oat", "design_oat_c"), ("oa_wbt", "design_oa_wbt_c")):
        series, design = inp.get(role), inp.number(key, float("nan"))
        if series is not None and not np.isnan(design):
            out = out | (series > design)
    return out


def _operating(inp: RuleInput) -> pd.Series:
    fan_on = inp["fan"] > 0.5
    occ = inp.get("occ")
    return fan_on & (occ > 0.5) if occ is not None else fan_on


def _zone_too_warm(inp: RuleInput) -> Verdict:
    operating = _operating(inp)
    pulled_down = minutes_in_state(operating, inp.step) >= inp.config.apar.occupancy_delay_min
    upper = inp.number("cooling_setpoint_c", inp.number("setpoint_c", float("nan")))
    evaluable = operating & pulled_down & ~beyond_design(inp)
    return verdict(evaluable, inp["zone_temp"] - upper - inp.config.zone.eps_t)


def _ets_energy_balance(inp: RuleInput) -> Verdict:
    """Each local day: the heat the ETS's own flow and temperatures show against its building's
    chilled-water meter. Days with under 20 hours of either, or under a tenth of the ETS's
    99th-percentile daily load, are not judged."""
    plant = inp.config.plant
    index = pd.DatetimeIndex(inp.frame.index)
    day = pd.Series(local_index(index, inp.text("tz", inp.config.context.timezone)).normalize(), index=index)
    hours = inp.step.total_seconds() / 3600.0
    kw = inp["chw_flow"] * WATER_KJ_PER_L_K * (inp["chwr_temp"] - inp["chws_temp"])
    computed = pd.Series(pd.Series(kw * hours).groupby(day).sum(min_count=1), dtype=float)
    computed_hours = pd.Series(kw.notna().groupby(day).sum(), dtype=float) * hours
    hourly = inp["chw_meter"].groupby(index.floor("h")).first()
    meter_day = pd.Series(day.groupby(index.floor("h")).first().to_numpy(), index=hourly.index)
    metered = pd.Series(hourly.groupby(meter_day).sum(min_count=1), dtype=float)
    metered_hours = pd.Series(hourly.notna().groupby(meter_day).sum(), dtype=float)
    days = computed.index.union(metered.index)
    c, m = computed.reindex(days), metered.reindex(days)
    if not bool(c.notna().to_numpy().any()):
        return verdict(pd.Series(False, index=index), pd.Series(np.nan, index=index))
    top = float(np.nanquantile(c.to_numpy(dtype=float), 0.99))
    covered = (computed_hours.reindex(days).fillna(0.0) >= 20.0) & (
        metered_hours.reindex(days).fillna(0.0) >= 20.0
    )
    judged = pd.Series(covered & (c >= plant.min_flow_fraction * top) & m.notna(), dtype=bool)
    mismatch = pd.Series((m - c).abs() / np.maximum(m, c), dtype=float) - plant.balance_tolerance
    on_day = day.to_numpy()
    per_sample = pd.Series(judged.reindex(on_day).fillna(False).to_numpy(dtype=bool), index=index)
    excess = pd.Series(mismatch.reindex(on_day).to_numpy(dtype=float), index=index)
    return verdict(per_sample, excess)


def _explain_warm(params: Mapping[str, object], config: FddConfig, case: FaultCase) -> str:
    if not config.weather.aware:
        return "Judged in every hour (the run was not weather-aware)."
    return (
        "Hours hotter or more humid outside than the site's design condition (99.6th percentile of "
        "its first year of weather) were not judged."
    )


def _explain_balance(params: Mapping[str, object], config: FddConfig, case: FaultCase) -> str:
    return (
        f"The ETS flow and temperatures, at {WATER_KJ_PER_L_K} kJ per litre and kelvin, and the "
        f"building's chilled-water meter disagree by more than {config.plant.balance_tolerance:.0%} "
        "of the larger over a whole day; one of them is wrong, so a saving read from that meter is "
        "not trusted until it is checked."
    )


CAMPUS_V2_RULES: tuple[RuleSpec, ...] = (
    RuleSpec(
        id="zone_too_warm",
        code="ZONE-WARM",
        title="Zone warmer than its setpoint while served, within the design weather",
        equipment=Label.ZONE,
        diagnosis=Diagnosis.COMFORT,
        source="Barid (first principles), APAR temperature tolerance, ASHRAE 0.4 % design condition",
        required=("zone_temp", "fan"),
        optional=("occ",),
        unit="degC",
        scale=3.0,
        symptom="the zone stayed warmer than its cooling setpoint while its unit was running, in "
        "weather the plant is designed for",
        causes=(
            "cooling coil or valve not delivering",
            "supply air too warm (chilled water too warm, or a low delta-T at the ETS)",
            "zone load above design (door left open, crowding, equipment)",
            "zone sensor drift",
        ),
        repairs=(
            "Restore the cooling coil and valve serving {place}",
            "Lower the supply-air temperature for {place}, or fix a low delta-T at the station",
            "Reduce the load on {place}: close the doors, spread people and equipment",
            "Recalibrate the room sensor of {place}",
        ),
        condition=_zone_too_warm,
        explain=_explain_warm,
        safety_floor=True,
        default=False,
    ),
    RuleSpec(
        id="ets_energy_balance",
        code="DC-BALANCE",
        title="ETS heat and the building's chilled-water meter disagree",
        equipment=Label.ETS,
        diagnosis=Diagnosis.METERING,
        source="Barid (energy balance across the ETS)",
        required=("chws_temp", "chwr_temp", "chw_flow", "chw_meter"),
        optional=(),
        unit="ratio",
        scale=0.5,
        symptom="the heat the ETS flow and temperatures show and the building's chilled-water meter "
        "disagreed by more than the tolerance over whole days",
        causes=(
            "flow meter fouled, mis-scaled or out of calibration",
            "temperature sensor drift at the ETS",
            "energy meter configuration (pulse value, units) wrong",
            "a branch metered twice or not at all",
        ),
        repairs=(
            "Clean, rescale or recalibrate the flow meter of {place}",
            "Recalibrate the temperature sensors of {place}",
            "Correct the energy meter configuration of {place}",
            "Meter each branch behind {place} exactly once",
        ),
        condition=_ets_energy_balance,
        explain=_explain_balance,
    ),
)
