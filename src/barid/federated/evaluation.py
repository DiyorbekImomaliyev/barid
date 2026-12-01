"""Scoring forecasts per meter, per client and per day.

Each meter is scored on its normalised test-year series with the Guideline 14 metrics at
``p = 0`` (out-of-sample), so CV(RMSE) and NMBE equal what they would be in the meter's own
units. MAE is reported normalised too (NMAE, percent of the meter's mean), because absolute
kWh are not comparable across meters, and are meaningless for Eagle.

For the Diebold-Mariano tests, squared errors are averaged over a client's meters and over
the hours of each day, giving one loss per day: averaging within days removes the strong
intra-day autocorrelation that would otherwise make hourly DM tests far too confident.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from barid.federated.dataset import ClientData
from barid.stats.metrics import HOURLY, fit_metrics

__all__ = ["ClientScore", "Predictor", "score_client", "stacked_rows"]

F32 = npt.NDArray[np.float32]
F64 = npt.NDArray[np.float64]
Predictor = Callable[[F32], F64]


@dataclass(frozen=True, slots=True)
class ClientScore:
    cv_rmse: F64
    """Per-meter CV(RMSE), percent."""
    nmbe: F64
    nmae: F64
    daily_se: F64
    """Mean squared normalised error per test day, averaged over the client's meters."""

    def summary(self) -> dict[str, float]:
        passing = (self.cv_rmse <= HOURLY.cv_rmse_pct) & (np.abs(self.nmbe) <= HOURLY.nmbe_pct)
        return {
            "cv_rmse": float(np.nanmedian(self.cv_rmse)),
            "nmbe": float(np.nanmedian(self.nmbe)),
            "nmae": float(np.nanmedian(self.nmae)),
            "g14_pass_pct": float(100.0 * passing.mean()),
        }


def stacked_rows(client: ClientData) -> F32:
    """Test-year features for every (hour, meter), hour-major: row ``i * n_meters + j``."""
    hours, meters = client.test.hours, client.meter_x
    n_h, n_m = hours.shape[0], meters.shape[0]
    return np.hstack([np.repeat(hours, n_m, axis=0), np.tile(meters, (n_h, 1))])


def score_client(client: ClientData, predictor: Predictor) -> ClientScore:
    """Score one predictor on a client's test year."""
    y = client.test.y.astype(np.float64)
    n_h, n_m = y.shape
    valid_hours = np.isfinite(client.test.hours).all(axis=1)
    predictions = np.asarray(predictor(stacked_rows(client)), dtype=np.float64).reshape(n_h, n_m)
    predictions[~valid_hours] = np.nan
    metrics = [fit_metrics(y[:, j], predictions[:, j], n_params=0) for j in range(n_m)]
    squared = (y - predictions) ** 2
    finite = np.isfinite(squared)
    per_hour = finite.sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        hourly = np.where(per_hour > 0, np.where(finite, squared, 0.0).sum(axis=1) / per_hour, np.nan)
    days = client.test.index.normalize()
    _, day_of_row = np.unique(days, return_inverse=True)
    sums = np.bincount(day_of_row, weights=np.nan_to_num(hourly), minlength=day_of_row.max() + 1)
    counts = np.bincount(
        day_of_row, weights=np.isfinite(hourly).astype(float), minlength=day_of_row.max() + 1
    )
    with np.errstate(invalid="ignore", divide="ignore"):
        daily = np.where(counts > 0, sums / counts, np.nan)
    return ClientScore(
        cv_rmse=np.array([m.cv_rmse_pct for m in metrics]),
        nmbe=np.array([m.nmbe_pct for m in metrics]),
        nmae=np.array([m.nmae_pct for m in metrics]),
        daily_se=daily,
    )
