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
import pandas as pd

from barid.federated.dataset import ClientData
from barid.stats.metrics import HOURLY, fit_metrics

__all__ = [
    "ClientScore",
    "Predictor",
    "naive_predictions",
    "score_client",
    "score_predictions",
    "stacked_rows",
]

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
    """Score one predictor on a client's test year.

    A model must forecast every scored hour: a meter with a non-finite prediction there (a model
    that overflowed, as heavy differential-privacy noise can make it) scores an infinite error,
    rather than being scored on the hours that happen to be finite.
    """
    n_h, n_m = client.test.y.shape
    with np.errstate(over="ignore", invalid="ignore"):
        predictions = np.asarray(predictor(stacked_rows(client)), dtype=np.float64).reshape(n_h, n_m)
    return score_predictions(client, predictions, must_cover=True)


def naive_predictions(client: ClientData, lag_hours: int) -> F64:
    """Each meter's own normalised reading ``lag_hours`` before every test hour (NaN where it is missing).

    The seasonal naive forecast: "the same hour one week earlier" at 168, "the same hour the day
    before" at 24. Unlike the models it reads the building's past load, so it cannot serve a
    building with no history; the first test week reads the last week of the training year.
    """
    index = client.train.index.append(client.test.index)
    readings = pd.DataFrame(np.vstack([client.train.y, client.test.y]).astype(np.float64), index=index)
    readings = readings[~readings.index.duplicated(keep="first")]
    lagged = readings.shift(freq=f"{lag_hours}h").reindex(client.test.index)
    return lagged.to_numpy(dtype=np.float64)


def score_predictions(client: ClientData, predictions: F64, *, must_cover: bool = False) -> ClientScore:
    """Score an (hour, meter) array of test-year predictions; hours with missing weather are not scored.

    With ``must_cover`` a meter missing a prediction on any scored hour gets an infinite error; without
    it (a naive forecast has nothing to repeat where a reading is missing) such hours are skipped, and
    a meter with no scored hour at all has no score (NaN).
    """
    y = client.test.y.astype(np.float64)
    n_m = y.shape[1]
    valid_hours = np.isfinite(client.test.hours).all(axis=1)
    predictions = np.array(predictions, dtype=np.float64)
    predictions[~valid_hours] = np.nan
    scored = np.isfinite(y) & valid_hours[:, None]
    covered = scored & np.isfinite(predictions)
    cv, nmbe, nmae = np.full(n_m, np.nan), np.full(n_m, np.nan), np.full(n_m, np.nan)
    for j in range(n_m):
        if must_cover and (covered[:, j] != scored[:, j]).any():
            cv[j], nmae[j] = np.inf, np.inf
        elif covered[:, j].any():
            m = fit_metrics(y[:, j], predictions[:, j], n_params=0)
            cv[j], nmbe[j], nmae[j] = m.cv_rmse_pct, m.nmbe_pct, m.nmae_pct
    with np.errstate(over="ignore", invalid="ignore"):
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
        cv_rmse=cv,
        nmbe=nmbe,
        nmae=nmae,
        daily_se=daily,
    )
