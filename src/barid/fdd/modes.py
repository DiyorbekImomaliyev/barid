"""APAR operating modes and the settling mask that keeps rules quiet during transients.

APAR judges an AHU differently in each operating mode: a supply-air temperature that is fine
while heating is a fault while cooling. The mode is inferred from the control signals, not
from a mode point, because most controllers do not expose one. Rules are also suppressed
for a while after the unit starts and after every mode change, so start-up and changeover
transients are not reported as faults (NISTIR 7365, section 4).
"""

from __future__ import annotations

from enum import IntEnum
from typing import cast

import numpy as np
import pandas as pd

from barid.fdd.config import AparThresholds

__all__ = ["Mode", "classify_modes", "infer_step", "minutes_in_state", "settled", "step_minutes"]


class Mode(IntEnum):
    """APAR modes 1-5, plus the two states left when the damper position is unknown."""

    OFF = 0
    HEATING = 1
    """Coil off at minimum outdoor air: heating, or idle when no heating valve is bound."""
    FREE_COOLING = 2
    MECH_COOLING_FULL_OA = 3
    MECH_COOLING_MIN_OA = 4
    UNKNOWN = 5
    """Signals that no correct sequence produces, e.g. economising while cooling mechanically."""
    COOLING = 6
    """Cooling valve open, damper position unknown."""
    NOT_COOLING = 7
    """Cooling valve closed (or absent), damper position unknown."""


MECHANICAL_COOLING = frozenset({Mode.MECH_COOLING_FULL_OA, Mode.MECH_COOLING_MIN_OA, Mode.COOLING})
COIL_OFF = frozenset({Mode.HEATING, Mode.FREE_COOLING, Mode.NOT_COOLING})


def infer_step(index: pd.DatetimeIndex) -> pd.Timedelta:
    """The sampling interval of a series (median spacing, so a few gaps do not distort it)."""
    if len(index) < 2:
        return cast(pd.Timedelta, pd.Timedelta(minutes=1))
    return cast(pd.Timedelta, pd.Timedelta(int(np.median(np.diff(index.asi8))), unit=index.unit))


def step_minutes(step: pd.Timedelta) -> float:
    return step.total_seconds() / 60.0


def classify_modes(
    fan_on: pd.Series,
    cooling_valve: pd.Series | None,
    oa_damper: pd.Series | None,
    *,
    oa_damper_min: float,
    heating_valve: pd.Series | None = None,
    apar: AparThresholds,
) -> pd.Series:
    """Infer the APAR mode of every sample from fan, valve and damper commands."""
    on = fan_on.to_numpy(dtype=bool)
    index = fan_on.index
    n = len(index)
    ccv = cooling_valve.to_numpy(dtype=float) if cooling_valve is not None else np.zeros(n)
    cooling = ccv > apar.eps_cc
    heating = (
        heating_valve.to_numpy(dtype=float) > apar.eps_hc if heating_valve is not None else np.zeros(n, bool)
    )
    if oa_damper is None:
        mode = np.where(cooling & ~heating, Mode.COOLING, Mode.NOT_COOLING)
        mode = np.where(cooling & heating, Mode.UNKNOWN, mode)
    else:
        oad = oa_damper.to_numpy(dtype=float)
        full_oa = oad >= 1.0 - apar.eps_d
        min_oa = oad <= oa_damper_min + apar.eps_d
        mode = np.select(
            [
                cooling & heating,
                heating,
                cooling & full_oa,
                cooling & min_oa,
                cooling,
                ~min_oa,
            ],
            [
                Mode.UNKNOWN,
                Mode.HEATING,
                Mode.MECH_COOLING_FULL_OA,
                Mode.MECH_COOLING_MIN_OA,
                Mode.UNKNOWN,
                Mode.FREE_COOLING,
            ],
            default=Mode.HEATING,
        )
        mode = np.where(np.isnan(oad), Mode.UNKNOWN, mode)
    if cooling_valve is None:
        mode = np.full(n, Mode.NOT_COOLING)
    else:
        mode = np.where(np.isnan(ccv), Mode.UNKNOWN, mode)
    return pd.Series(np.where(on, mode, Mode.OFF).astype(np.int8), index=index, name="mode")


def minutes_in_state(state: pd.Series, step: pd.Timedelta) -> pd.Series:
    """Minutes elapsed since ``state`` last changed value (0 on the first sample of a run)."""
    values = state.to_numpy()
    n = len(values)
    if n == 0:
        return pd.Series(np.zeros(0), index=state.index)
    changed = np.ones(n, dtype=bool)
    changed[1:] = values[1:] != values[:-1]
    positions = np.arange(n)
    run_start = np.maximum.accumulate(np.where(changed, positions, 0))
    return pd.Series((positions - run_start) * step_minutes(step), index=state.index)


def settled(operating: pd.Series, mode: pd.Series, step: pd.Timedelta, apar: AparThresholds) -> pd.Series:
    """Samples where the unit has run long enough, and kept its mode long enough, to be judged."""
    since_start = minutes_in_state(operating.astype(bool), step)
    since_switch = minutes_in_state(mode, step)
    ok = (
        operating.astype(bool)
        & (since_start >= apar.occupancy_delay_min)
        & (since_switch >= apar.mode_switch_delay_min)
    )
    return ok.rename("settled")
