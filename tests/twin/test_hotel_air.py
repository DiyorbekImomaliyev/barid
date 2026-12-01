"""The hotel's array psychrometrics agree with psychrolib, which the campus uses."""

from __future__ import annotations

import numpy as np
import psychrolib
import pytest

from barid.twin.hotel.air import (
    enthalpy_kj_per_kg,
    humidity_ratio,
    relative_humidity_pct,
    saturation_pressure_pa,
)

psychrolib.SetUnitSystem(psychrolib.SI)
P = 101325.0
STATES = [(12.0, 95.0), (24.0, 50.0), (28.0, 70.0), (36.5, 45.0)]


@pytest.mark.parametrize(("t", "rh"), STATES)
def test_saturation_pressure_and_humidity_ratio_match_psychrolib(t: float, rh: float) -> None:
    assert float(saturation_pressure_pa(t)) == pytest.approx(psychrolib.GetSatVapPres(t), rel=1e-5)
    w = float(humidity_ratio(t, rh, P))
    assert w == pytest.approx(psychrolib.GetHumRatioFromRelHum(t, rh / 100.0, P), rel=1e-5)
    assert float(enthalpy_kj_per_kg(t, w)) == pytest.approx(psychrolib.GetMoistAirEnthalpy(t, w) / 1000.0)


def test_relative_humidity_round_trips_and_caps_at_100() -> None:
    t = np.array([s[0] for s in STATES])
    rh = np.array([s[1] for s in STATES])
    assert relative_humidity_pct(t, humidity_ratio(t, rh, P), P) == pytest.approx(rh)
    assert float(relative_humidity_pct(20.0, 0.05, P)) == 100.0
