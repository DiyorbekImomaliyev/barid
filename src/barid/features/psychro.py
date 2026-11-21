"""Psychrometrics (SI units) for cooling-load features, via psychrolib (ASHRAE Handbook equations).

Dry-bulb temperature alone hides most of the Gulf cooling load: in a Doha August a large
share of the coil's work is removing moisture, which shows up in humidity ratio and
enthalpy rather than in temperature. Weather stations report dew point (BDG2, ERA5) or
relative humidity, so both entry points are provided.

psychrolib works on scalars, so the wrappers vectorise it; NaN inputs give NaN outputs.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import numpy.typing as npt
import psychrolib

__all__ = [
    "STANDARD_PRESSURE_PA",
    "dew_point_c",
    "humidity_ratio",
    "moist_air_enthalpy_kj_per_kg",
    "relative_humidity_from_dew_point",
    "wet_bulb_c",
]

psychrolib.SetUnitSystem(psychrolib.SI)

STANDARD_PRESSURE_PA = 101_325.0

ArrayLike = npt.ArrayLike
FloatArray = npt.NDArray[np.float64]


def _vectorised(func: Callable[..., float], *args: ArrayLike) -> FloatArray:
    arrays = np.broadcast_arrays(*(np.asarray(a, dtype=float) for a in args))
    out = np.full(arrays[0].shape, np.nan)
    valid = np.logical_and.reduce([np.isfinite(a) for a in arrays])
    flat = [a[valid] for a in arrays]
    out[valid] = [func(*values) for values in zip(*flat, strict=True)]
    return out


def _clip_rh(rh_percent: ArrayLike) -> FloatArray:
    # Station humidity occasionally reads 100.4 %; psychrolib rejects anything above 1.
    return np.clip(np.asarray(rh_percent, dtype=float), 0.0, 100.0) / 100.0


def relative_humidity_from_dew_point(t_dry_c: ArrayLike, t_dew_c: ArrayLike) -> FloatArray:
    """Relative humidity in percent. A dew point above dry-bulb (sensor noise) is capped at 100 %."""
    t_dry = np.asarray(t_dry_c, dtype=float)
    t_dew = np.minimum(np.asarray(t_dew_c, dtype=float), t_dry)
    return 100.0 * _vectorised(psychrolib.GetRelHumFromTDewPoint, t_dry, t_dew)


def dew_point_c(t_dry_c: ArrayLike, rh_percent: ArrayLike) -> FloatArray:
    """Dew-point temperature in degC."""
    rh = np.maximum(_clip_rh(rh_percent), 1e-4)  # log(0) at exactly dry air
    return _vectorised(psychrolib.GetTDewPointFromRelHum, t_dry_c, rh)


def wet_bulb_c(
    t_dry_c: ArrayLike, rh_percent: ArrayLike, pressure_pa: ArrayLike = STANDARD_PRESSURE_PA
) -> FloatArray:
    """Thermodynamic wet-bulb temperature in degC (iterative solve in psychrolib)."""
    return _vectorised(psychrolib.GetTWetBulbFromRelHum, t_dry_c, _clip_rh(rh_percent), pressure_pa)


def humidity_ratio(
    t_dry_c: ArrayLike, rh_percent: ArrayLike, pressure_pa: ArrayLike = STANDARD_PRESSURE_PA
) -> FloatArray:
    """Humidity ratio in kg of water vapour per kg of dry air."""
    return _vectorised(psychrolib.GetHumRatioFromRelHum, t_dry_c, _clip_rh(rh_percent), pressure_pa)


def moist_air_enthalpy_kj_per_kg(t_dry_c: ArrayLike, hum_ratio: ArrayLike) -> FloatArray:
    """Moist-air enthalpy in kJ per kg of dry air (psychrolib returns J/kg)."""
    return _vectorised(psychrolib.GetMoistAirEnthalpy, t_dry_c, hum_ratio) / 1000.0
