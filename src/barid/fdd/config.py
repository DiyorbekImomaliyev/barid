"""Thresholds for the fault-detection rules, fixed before any evaluation.

The AHU defaults are the recommended parameters of NISTIR 7365 (Schein, 2006), Table 4.1,
for the AHU Performance Assessment Rules (APAR). They are used as published; nothing here was
fitted to the LBNL files the rules are scored on. Values that APAR does not cover (actuator
feedback, zones, district cooling, timetables) are Barid's own and are justified field by
field. All temperatures are in degrees Celsius and all actuator signals are fractions 0-1.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "AhuDefaults",
    "AparThresholds",
    "ContextThresholds",
    "FddConfig",
    "FunctionSpaceThresholds",
    "GuestRoomThresholds",
    "LearnedThresholds",
    "PlantThresholds",
    "StreamThresholds",
    "WeatherThresholds",
    "ZoneThresholds",
]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AparThresholds(_Frozen):
    """NISTIR 7365 Table 4.1, in SI units."""

    eps_t: float = Field(default=2.0, description="Temperature tolerance (degC).")
    eps_cc: float = Field(default=0.02, description="Cooling-coil valve tolerance for 'fully open/closed'.")
    eps_hc: float = Field(default=0.02, description="Heating-coil valve tolerance.")
    eps_d: float = Field(default=0.02, description="Outdoor-air damper tolerance.")
    eps_f: float = Field(default=0.3, description="Outdoor-air fraction tolerance.")
    dt_supply_fan: float = Field(default=1.1, description="Temperature rise across the supply fan (degC).")
    dt_return_fan: float = Field(default=1.1, description="Temperature rise across the return fan (degC).")
    dt_min: float = Field(
        default=5.6, description="Minimum |RAT - OAT| for the outdoor-air fraction to be trusted."
    )
    occupancy_delay_min: int = Field(
        default=90, description="Rules stay silent this long after the fan starts."
    )
    mode_switch_delay_min: int = Field(
        default=60, description="Rules stay silent this long after a mode change."
    )
    persistence_min: int = Field(
        default=60, description="A condition must hold this long before it is a fault."
    )


class AhuDefaults(_Frozen):
    """Design values used only when the AHU node does not carry its own."""

    min_oa_damper: float = Field(default=0.1, description="Minimum outdoor-air damper command (fraction).")
    min_oa_fraction: float = Field(
        default=0.1, description="Design minimum outdoor-air fraction, (Qoa/Qsa)min in APAR R2 and R18."
    )


class ZoneThresholds(_Frozen):
    """Terminal-unit and zone rules (not part of APAR)."""

    eps_t: float = Field(default=2.0, description="Zone temperature tolerance (degC); APAR's eps_t, reused.")
    eps_feedback: float = Field(
        default=0.05,
        description="Actuator position may differ from its command by this much (5% of stroke: "
        "two and a half times APAR's 2% saturation tolerance, to allow for hysteresis).",
    )


class PlantThresholds(_Frozen):
    """District-cooling energy transfer station (ETS) rules (first principles, not APAR)."""

    design_delta_t: float = Field(
        default=8.0,
        description="Design chilled-water temperature difference (degC) when the ETS node carries none.",
    )
    eps_delta_t: float = Field(default=2.0, description="How far below design the delta-T may fall (degC).")
    min_flow_fraction: float = Field(
        default=0.1,
        description="Below this fraction of the observed peak flow the delta-T is not judged (no load).",
    )
    balance_tolerance: float = Field(
        default=0.2,
        description="Share by which the heat the ETS sensors compute (flow x delta-T) may differ from "
        "the building's chilled-water meter in one hour: two independent instruments and an hourly "
        "average, so only a gross disagreement (a meter or sensor fault) counts.",
    )


class GuestRoomThresholds(_Frozen):
    """Guest-room control, as ASHRAE 90.1-2019 addendum bk (section 6.4.3.3.5) states it.

    A reference standard, not local law: Qatar's adoption of 90.1 for hotels is not verified.
    The humidity values are Barid's editable proposals, not taken from any standard.
    """

    unrented_setpoint_c: float = Field(
        default=(80.0 - 32.0) / 1.8,
        description="Unrented and unoccupied: the cooling set point resets to 80 degF (26.7 degC) or higher.",
    )
    rented_rise_k: float = Field(
        default=4.0 / 1.8,
        description="Rented and unoccupied: the set point rises by at least 4 degF (about 2.2 K).",
    )
    setback_min: int = Field(default=20, description="Either setback is due within 20 minutes.")
    pre_arrival_min: int = Field(
        default=60,
        description="Exception 1: set points may return up to 60 minutes before a scheduled arrival.",
    )
    setpoint_tolerance_k: float = Field(
        default=0.1,
        description="Set points are commands, not measurements: the tolerance only absorbs unit "
        "rounding (80 degF is 26.67 degC).",
    )
    humidity_alarm_pct: float = Field(
        default=65.0, description="Relative-humidity alarm (editable proposal; the cap is 60 %)."
    )
    humidity_persistence_min: int = Field(
        default=240,
        description="How long a room must stay above the alarm: four hours, so a shower or a door "
        "left open does not count as a humidity fault.",
    )


class FunctionSpaceThresholds(_Frozen):
    """Units that serve rooms booked through an events calendar (Barid's own allowances)."""

    precool_min: int = Field(
        default=120,
        description="Cooling may start this long before a booking: a large hall's optimum start "
        "rarely needs more than two hours.",
    )
    after_min: int = Field(default=60, description="Cooling may run this long after a booking ends.")


class LearnedThresholds(_Frozen):
    """Rules that compare a unit with its own development period (the first weeks of its data).

    The development period is assumed healthy, and nothing learned from it is scored: scoring
    starts after it.
    """

    development_days: int = Field(default=56, description="Length of the development period (8 weeks).")
    speed_band: float = Field(
        default=0.10,
        description="A fan speed within this much (fraction of full speed) of its learned reduced level "
        "is reduced; five times APAR's 2 % actuator tolerance, for a modulating signal.",
    )
    reheat_share: float = Field(
        default=0.10,
        description="A unit that heats and cools at once in this share of its running development "
        "hours reheats by design (a dehumidifying unit) and is not judged for it.",
    )


class WeatherThresholds(_Frozen):
    """Weather-aware zone rules: a hot, humid hour is not a fault by itself."""

    aware: bool = Field(
        default=False,
        description="Gate the overcooling zone rules on the weather (on in the hotel build; off in the "
        "campus build until its recorded sessions are re-recorded, because it changes their findings).",
    )
    design_quantile: float = Field(
        default=0.996,
        description="Hours hotter or more humid than the site's 0.4 % design condition (the annual "
        "99.6th percentile of dry bulb or wet bulb over the development year, as ASHRAE defines its "
        "cooling design conditions) are beyond design: a warm zone then is not a fault.",
    )
    development_days: int = Field(
        default=365, description="The development year the design condition is read from."
    )


class StreamThresholds(_Frozen):
    """Data gaps: a stream silent long enough that the rules reading it cannot judge."""

    gap_hours: float = Field(
        default=6.0,
        description="A stream with no value for this long has a data gap (six hourly samples).",
    )


class ContextThresholds(_Frozen):
    """Rules that join telemetry with the timetable and the calendar."""

    weekend_dows: tuple[int, ...] = Field(
        default=(5, 6),
        description="ISO weekdays of the weekend when the site gives none (Qatar: Fri=5, Sat=6).",
    )
    timezone: str = Field(default="Asia/Qatar", description="Site time zone when the site node gives none.")
    ramadan_hours: tuple[int, int] = Field(
        default=(9 * 60, 14 * 60),
        description="Working window in Ramadan (minutes after midnight) when the event gives none: "
        "Qatar's government offices work 09:00-14:00 during the month.",
    )
    precool_min: int = Field(default=30, description="Cooling may start this long before a scheduled class.")
    overcool_band: float = Field(
        default=1.0,
        description="An unscheduled zone more than this far below its comfort setpoint is being "
        "overcooled for nobody (degC); within the band it may simply be coasting at setpoint.",
    )


class FddConfig(_Frozen):
    """Every threshold the rules use. Serialised into each report so a result names its inputs."""

    apar: AparThresholds = AparThresholds()
    ahu: AhuDefaults = AhuDefaults()
    zone: ZoneThresholds = ZoneThresholds()
    plant: PlantThresholds = PlantThresholds()
    context: ContextThresholds = ContextThresholds()
    guest_room: GuestRoomThresholds = GuestRoomThresholds()
    function_space: FunctionSpaceThresholds = FunctionSpaceThresholds()
    learned: LearnedThresholds = LearnedThresholds()
    weather: WeatherThresholds = WeatherThresholds()
    stream: StreamThresholds = StreamThresholds()
    case_gap_hours: float = Field(
        default=168.0,
        description="Episodes of one rule on one piece of equipment closer than this are one fault "
        "case (a week, so weekends and holidays do not split a persistent fault).",
    )
