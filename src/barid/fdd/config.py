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
    "PlantThresholds",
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
    case_gap_hours: float = Field(
        default=168.0,
        description="Episodes of one rule on one piece of equipment closer than this are one fault "
        "case (a week, so weekends and holidays do not split a persistent fault).",
    )
