"""Moist-air properties as array formulas, for the hotel's hourly moisture balance.

The campus looks psychrometrics up once per distinct value through psychrolib
(:mod:`barid.features.psychro`). A guest room's humidity is a state that changes every hour in
300 rooms, so the hotel needs the same equations on arrays: the ASHRAE Handbook,
Fundamentals 2017, chapter 1, for saturation pressure over liquid water (Hyland and Wexler,
eq. 6), humidity ratio (eq. 20 and 22) and moist-air enthalpy (eq. 32).
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from barid.features.psychro import STANDARD_PRESSURE_PA

__all__ = [
    "H_FG_J_PER_KG",
    "enthalpy_kj_per_kg",
    "humidity_ratio",
    "relative_humidity_pct",
    "saturation_pressure_pa",
]

FloatArray = npt.NDArray[np.float64]
ArrayLike = npt.ArrayLike

H_FG_J_PER_KG = 2.45e6
"""Latent heat of condensation near room temperature."""
_EPSILON = 0.621945
_C8, _C9, _C10, _C11, _C12, _C13 = (
    -5.8002206e3,
    1.3914993,
    -4.8640239e-2,
    4.1764768e-5,
    -1.4452093e-8,
    6.5459673,
)


def saturation_pressure_pa(t_c: ArrayLike) -> FloatArray:
    """Saturation vapour pressure over liquid water, Pa (valid 0-200 degC)."""
    t = np.asarray(t_c, dtype=np.float64) + 273.15
    return np.exp(_C8 / t + _C9 + _C10 * t + _C11 * t**2 + _C12 * t**3 + _C13 * np.log(t))


def humidity_ratio(
    t_c: ArrayLike, rh_pct: ArrayLike, pressure_pa: float = STANDARD_PRESSURE_PA
) -> FloatArray:
    """Humidity ratio, kg of water per kg of dry air."""
    pw = np.asarray(rh_pct, dtype=np.float64) / 100.0 * saturation_pressure_pa(t_c)
    return _EPSILON * pw / (pressure_pa - pw)


def relative_humidity_pct(
    t_c: ArrayLike, w: ArrayLike, pressure_pa: float = STANDARD_PRESSURE_PA
) -> FloatArray:
    """Relative humidity, percent, capped at 100."""
    w_arr = np.asarray(w, dtype=np.float64)
    pw = pressure_pa * w_arr / (_EPSILON + w_arr)
    return np.minimum(100.0 * pw / saturation_pressure_pa(t_c), 100.0)


def enthalpy_kj_per_kg(t_c: ArrayLike, w: ArrayLike) -> FloatArray:
    """Moist-air enthalpy, kJ per kg of dry air."""
    t = np.asarray(t_c, dtype=np.float64)
    return 1.006 * t + np.asarray(w, dtype=np.float64) * (2501.0 + 1.86 * t)
