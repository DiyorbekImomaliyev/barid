"""LightGBM on the same features: the strong tabular reference.

Gradient-boosted trees won the ASHRAE Great Energy Predictor III competition on this very
data, so a pooled LightGBM is the honest upper bound for what centralising every client's
readings could buy. Trees have no parameter average, which is why it is a reference and not
a federated strategy.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import lightgbm as lgb
import numpy as np
import numpy.typing as npt

from barid.federated.dataset import ClientData
from barid.federated.evaluation import Predictor

__all__ = ["GBMConfig", "fit_gbm"]

F32 = npt.NDArray[np.float32]
F64 = npt.NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class GBMConfig:
    rounds: int = 400
    learning_rate: float = 0.05
    num_leaves: int = 63
    min_data_in_leaf: int = 200
    row_fraction: float = 0.5
    """Share of each client's training cells used (seeded), to bound memory and time."""
    num_threads: int = 2
    """Fixed, so a fit neither takes a shared machine's every core nor varies with it."""


def _training_rows(clients: Sequence[ClientData], config: GBMConfig, seed: int) -> tuple[F32, F32]:
    xs: list[F32] = []
    ys: list[F32] = []
    for k, client in enumerate(clients):
        rng = np.random.default_rng([seed, 4, k])
        cells = client.train.cells
        keep = rng.random(cells.shape[0]) < config.row_fraction
        x, y = client.rows(client.train, cells[keep])
        xs.append(x)
        ys.append(y)
    return np.vstack(xs), np.concatenate(ys)


def fit_gbm(clients: Sequence[ClientData], config: GBMConfig, seed: int) -> Predictor:
    """Fit one booster on the pooled rows of ``clients`` and return its predictor."""
    x, y = _training_rows(clients, config, seed)
    params = {
        "objective": "regression",
        "learning_rate": config.learning_rate,
        "num_leaves": config.num_leaves,
        "min_data_in_leaf": config.min_data_in_leaf,
        "feature_fraction": 0.9,
        "bagging_fraction": 0.8,
        "bagging_freq": 1,
        "seed": seed,
        "deterministic": True,
        "num_threads": config.num_threads,
        "force_row_wise": True,
        "verbose": -1,
    }
    booster = lgb.train(params, lgb.Dataset(x, label=y), num_boost_round=config.rounds)

    def predict(rows: F32) -> F64:
        out = np.full(rows.shape[0], np.nan)
        valid = np.isfinite(rows).all(axis=1)
        if valid.any():
            out[valid] = np.asarray(booster.predict(rows[valid]), dtype=np.float64)
        return out

    return predict
