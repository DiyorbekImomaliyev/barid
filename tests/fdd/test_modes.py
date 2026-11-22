"""APAR mode inference and the settling mask."""

from __future__ import annotations

import numpy as np
import pandas as pd

from barid.fdd.config import AparThresholds
from barid.fdd.modes import Mode, classify_modes, infer_step, minutes_in_state, settled

APAR = AparThresholds()


def _series(values: list[float]) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2026-01-01", periods=len(values), freq="min", tz="UTC"))


def test_modes_follow_valve_and_damper_commands() -> None:
    fan = _series([0, 1, 1, 1, 1, 1, 1]).astype(bool)
    ccv = _series([0.5, 0.5, 0.5, 0.5, 0.0, 0.0, 0.0])
    oad = _series([0.1, 0.1, 1.0, 0.5, 0.5, 0.1, np.nan])
    modes = classify_modes(fan, ccv, oad, oa_damper_min=0.1, apar=APAR).tolist()
    assert modes == [
        Mode.OFF,
        Mode.MECH_COOLING_MIN_OA,
        Mode.MECH_COOLING_FULL_OA,
        Mode.UNKNOWN,
        Mode.FREE_COOLING,
        Mode.HEATING,
        Mode.UNKNOWN,
    ]


def test_heating_valve_and_missing_damper() -> None:
    fan = _series([1, 1, 1, 1]).astype(bool)
    ccv = _series([0.0, 0.4, 0.4, 0.0])
    hcv = _series([0.5, 0.0, 0.5, 0.0])
    modes = classify_modes(fan, ccv, None, oa_damper_min=0.1, heating_valve=hcv, apar=APAR).tolist()
    assert modes == [Mode.NOT_COOLING, Mode.COOLING, Mode.UNKNOWN, Mode.NOT_COOLING]
    with_damper = classify_modes(
        fan, ccv, _series([0.1] * 4), oa_damper_min=0.1, heating_valve=hcv, apar=APAR
    )
    assert with_damper.iloc[0] == Mode.HEATING


def test_without_cooling_valve_the_unit_is_never_cooling() -> None:
    fan = _series([1, 1]).astype(bool)
    assert classify_modes(fan, None, None, oa_damper_min=0.1, apar=APAR).tolist() == [Mode.NOT_COOLING] * 2


def test_minutes_in_state_restarts_on_change() -> None:
    state = _series([1, 1, 1, 2, 2, 1])
    assert minutes_in_state(state, pd.Timedelta(minutes=1)).tolist() == [0, 1, 2, 0, 1, 0]
    assert minutes_in_state(state.iloc[:0], pd.Timedelta(minutes=1)).empty


def test_settled_waits_for_start_up_and_mode_changes() -> None:
    apar = AparThresholds(occupancy_delay_min=3, mode_switch_delay_min=2)
    operating = _series([0, 1, 1, 1, 1, 1, 1, 1]).astype(bool)
    mode = _series([0, 4, 4, 4, 4, 2, 2, 2])
    ok = settled(operating, mode, pd.Timedelta(minutes=1), apar).tolist()
    assert ok == [False, False, False, False, True, False, False, True]


def test_infer_step_uses_median_spacing() -> None:
    index = pd.DatetimeIndex(["2026-01-01 00:00", "2026-01-01 00:15", "2026-01-01 00:30", "2026-01-01 02:00"])
    assert infer_step(index) == pd.Timedelta(minutes=15)
    assert infer_step(index[:1]) == pd.Timedelta(minutes=1)
