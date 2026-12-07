"""Model, strategies, scoring and the Diebold-Mariano test on synthetic clients."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd
import pytest

from barid.federated.dataset import ClientData, Split
from barid.federated.dm import diebold_mariano
from barid.federated.evaluation import naive_predictions, score_client, score_predictions, stacked_rows
from barid.federated.model import (
    BYTES_PER_WEIGHT,
    MLPConfig,
    average,
    fingerprint,
    flatten,
    init_params,
    loss_and_grad,
    n_params,
    predict,
    train,
    wire_bytes,
)
from barid.federated.strategies import (
    FedConfig,
    RoundRecord,
    fine_tune,
    run_centralised,
    run_federated,
    run_local,
)


def _mse(params: list[np.ndarray], clients: list[ClientData]) -> float:
    total, count = 0.0, 0
    for c in clients:
        x, y = c.rows(c.test, c.test.cells)
        total += float(np.sum((predict(params, x) - y) ** 2))
        count += y.size
    return total / count


# --- Diebold-Mariano ---------------------------------------------------------------------


def test_dm_identical_losses_give_no_evidence() -> None:
    losses = np.random.default_rng(0).gamma(2.0, size=200)
    result = diebold_mariano(losses, losses)
    assert result.statistic == 0.0
    assert result.p_value == 1.0


def test_dm_matches_hand_computation_at_horizon_one() -> None:
    rng = np.random.default_rng(1)
    a, b = rng.normal(1.0, 1.0, 50) ** 2, rng.normal(1.2, 1.0, 50) ** 2
    d = a - b
    n = d.size
    dm = d.mean() / np.sqrt(np.mean((d - d.mean()) ** 2) / n)
    result = diebold_mariano(a, b, horizon=1)
    assert result.statistic == pytest.approx(dm * np.sqrt((n - 1) / n))
    assert result.n == n


def test_dm_detects_a_better_forecast_and_drops_nan_pairs() -> None:
    rng = np.random.default_rng(2)
    good = rng.gamma(2.0, 0.5, 365)
    bad = good + rng.gamma(2.0, 0.25, 365)
    good[10] = np.nan
    result = diebold_mariano(good, bad, horizon=7)
    assert result.statistic < 0
    assert result.p_value < 1e-6
    assert result.n == 364


def test_dm_constant_differential_and_bad_input() -> None:
    a = np.ones(20)
    assert diebold_mariano(a, a + 1).statistic == -np.inf
    with pytest.raises(ValueError, match="same shape"):
        diebold_mariano(a, np.ones(19))
    with pytest.raises(ValueError, match="horizon"):
        diebold_mariano(a[:3], a[:3], horizon=5)


# --- model -------------------------------------------------------------------------------


def test_model_helpers() -> None:
    config = MLPConfig(hidden=(4,))
    params = init_params(3, config, np.random.default_rng(0))
    assert n_params(params) == 3 * 4 + 4 + 4 * 1 + 1
    assert wire_bytes(params) == n_params(params) * BYTES_PER_WEIGHT
    assert flatten(params).size == n_params(params)
    assert fingerprint(params) == fingerprint([p.copy() for p in params])
    zeros = [np.zeros_like(p) for p in params]
    mean = average([params, zeros], [3, 1])
    assert np.allclose(flatten(mean), 0.75 * flatten(params))
    with pytest.raises(ValueError):
        average([params, zeros], [0, 0])
    out = predict(params, np.array([[0.1, 0.2, 0.3], [np.nan, 0.0, 0.0]]))
    assert np.isfinite(out[0])
    assert np.isnan(out[1])


def test_fedprox_term_pulls_towards_the_anchor() -> None:
    rng = np.random.default_rng(3)
    params = init_params(2, MLPConfig(hidden=(3,)), rng)
    anchor = [p + 1.0 for p in params]
    x, y = rng.normal(size=(16, 2)), rng.normal(size=16)
    plain, _ = loss_and_grad(params, x, y, anchor=None, mu=0.0)
    prox, grads = loss_and_grad(params, x, y, anchor=anchor, mu=0.5)
    assert prox > plain
    assert grads[0].shape == params[0].shape


def test_training_reduces_loss(clients: list[ClientData], fed_config: FedConfig) -> None:
    c = clients[0]
    start = init_params(5, fed_config.mlp, np.random.default_rng(0))

    def sample(rng: np.random.Generator, size: int) -> tuple[np.ndarray, np.ndarray]:
        return c.rows(c.train, c.train.cells[rng.integers(0, c.train.cells.shape[0], size)])

    trained, mean_loss = train(start, sample, 200, fed_config.mlp, np.random.default_rng(1))
    assert np.isfinite(mean_loss)
    assert _mse(trained, [c]) < _mse(start, [c])


# --- strategies --------------------------------------------------------------------------


def test_fedavg_records_every_round_and_is_deterministic(
    clients: list[ClientData], fed_config: FedConfig
) -> None:
    records: list[RoundRecord] = []
    model = run_federated(clients, fed_config, 0, strategy="fedavg", recorder=records.append)
    again = run_federated(clients, fed_config, 0, strategy="fedavg")
    assert fingerprint(model) == fingerprint(again)
    assert [r.round for r in records] == list(range(1, fed_config.rounds + 1))
    last = records[-1]
    assert last.weights_sha256 == fingerprint(model)
    # each client uploads its weighted update and loss, one 8-byte ring element per number
    assert last.bytes_up == (wire_bytes(model) + 8) * len(clients)
    assert {p.client for p in last.participants} == {"a", "b", "c"}
    # secure aggregation is on by default: the server sees no client's loss or update norm
    assert last.secure_aggregation
    assert all(p.n_samples > 0 and p.local_loss is None and p.update_norm is None for p in last.participants)
    assert last.train_loss is not None
    assert records[0].train_loss is not None
    assert last.train_loss < records[0].train_loss
    assert (last.epsilon, last.clip, last.noise_multiplier) == (None, None, 0.0)


def test_cluster_salt_changes_the_run(clients: list[ClientData], fed_config: FedConfig) -> None:
    plain = run_federated(clients, fed_config, 0, strategy="clustered_fedavg")
    salted = run_federated(clients, fed_config, 0, strategy="clustered_fedavg", cluster=0)
    assert fingerprint(plain) != fingerprint(salted)


def test_baselines_and_fine_tuning(clients: list[ClientData], fed_config: FedConfig) -> None:
    start = run_federated(clients, FedConfig(rounds=0, mlp=fed_config.mlp), 0, strategy="fedavg")
    central = run_centralised(clients, fed_config, 0)
    local = run_local(clients[0], fed_config, 0, n_inputs=5)
    tuned = fine_tune(central, clients[2], fed_config, 0)
    assert _mse(central, clients) < _mse(start, clients)
    assert _mse(local, clients[:1]) < _mse(start, clients[:1])
    assert _mse(tuned, clients[2:]) <= _mse(central, clients[2:]) * 1.05


# --- scoring -----------------------------------------------------------------------------


def test_perfect_forecast_scores_zero(make_client: Callable[..., ClientData]) -> None:
    client = make_client("p", seed=5)
    truth = client.test.y.astype(float).reshape(-1)
    score = score_client(client, lambda rows: truth.copy())
    assert stacked_rows(client).shape == (truth.size, 5)
    assert np.allclose(score.cv_rmse, 0)
    assert np.allclose(score.nmbe, 0)
    assert np.nanmax(score.daily_se) == 0
    assert score.daily_se.size == 21
    assert score.summary()["g14_pass_pct"] == 100.0


def test_naive_forecast_repeats_the_reading_a_lag_earlier_across_the_year_boundary(
    make_client: Callable[..., ClientData],
) -> None:
    base = make_client("n", seed=8, n_meters=2)
    hours = pd.date_range("2016-12-25", periods=24 * 14, freq="h")
    y = np.arange(hours.size * 2, dtype=np.float32).reshape(-1, 2) + 1.0
    y[3, 1] = np.nan  # a missing reading: the forecast a week later has nothing to repeat
    x = np.zeros((hours.size, base.train.hours.shape[1]), dtype=np.float32)
    cut = 7 * 24  # 25 to 31 December
    client = ClientData(
        "n",
        base.meters,
        base.meter_x,
        base.scale,
        Split(hours[:cut], x[:cut], y[:cut]),
        Split(hours[cut:], x[cut:], y[cut:]),
    )
    week = naive_predictions(client, 168)
    assert week.shape == client.test.y.shape
    assert np.array_equal(week[0], y[cut - 168])  # the first test hour repeats the training year's reading
    assert np.isnan(week[3 + 168 - cut, 1])
    assert np.array_equal(naive_predictions(client, 24)[30], y[cut + 30 - 24])
    perfect = score_predictions(client, client.test.y.astype(float))
    assert np.allclose(perfect.cv_rmse, 0)
    assert score_predictions(client, week).cv_rmse.shape == (2,)


def test_a_forecast_that_overflows_scores_an_infinite_error_not_a_partial_one(
    make_client: Callable[..., ClientData],
) -> None:
    client = make_client("o", seed=9)
    truth = client.test.y.astype(float).reshape(-1)
    broken = truth.copy()
    broken[: client.test.y.shape[1]] = np.inf  # the first hour, every meter
    assert np.isinf(score_client(client, lambda rows: broken).cv_rmse).all()
    assert np.isinf(score_client(client, lambda rows: np.full_like(truth, np.nan)).summary()["cv_rmse"])


def test_biased_forecast_fails_nmbe(make_client: Callable[..., ClientData]) -> None:
    client = make_client("q", seed=6)
    truth = client.test.y.astype(float).reshape(-1)
    summary = score_client(client, lambda rows: truth * 0.8).summary()
    assert summary["nmbe"] == pytest.approx(20.0, abs=0.5)
    assert summary["g14_pass_pct"] == 0.0


def test_split_cells_and_holdout(make_client: Callable[..., ClientData]) -> None:
    client = make_client("r", seed=7, days=90)
    hours_with_cells = set(client.train.cells[:, 0].tolist())
    assert 5 not in hours_with_cells  # missing weather
    assert not ((client.train.cells[:, 0] == 7) & (client.train.cells[:, 1] == 0)).any()
    held = client.holdout(1)
    assert bool(held.train.index[-1] < held.test.index[0])
    assert held.train.y.shape[0] + held.test.y.shape[0] == client.train.y.shape[0]
    x = client.meter_rows(client.test, 1)
    assert x.shape == (client.test.hours.shape[0], 5)
