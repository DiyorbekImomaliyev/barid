"""Training strategies: local-only, centralised, FedAvg, FedProx, clustered FedAvg, fine-tuning.

Every strategy gets the same budget of gradient samples, so differences come from where the
data may go, not from how long a model trained:

* federated: ``rounds`` rounds of ``local_steps`` momentum-SGD steps per client per round;
* local-only: each client alone for ``rounds * local_steps`` steps;
* centralised: one model on the pooled data for ``rounds * local_steps * n_clients`` steps.

Client randomness is seeded from (seed, round, client), so results do not depend on the
order clients are visited in. FedAvg weights clients by their number of training samples
(McMahan et al., 2017).

Each round's update reaches the server through secure aggregation unless it is switched off
(:mod:`barid.federated.secagg`): the server sees only the sum of the clients' weighted
updates, and the sample-weighted mean training loss, never one client's update, loss or
update norm. With ``PrivacyConfig.clip`` set the round is client-level DP-FedAvg (McMahan et
al., 2018): each client clips its update to norm ``clip`` and adds its share of Gaussian noise,
``N(0, sigma^2 clip^2 / n)``, before masking, so the sum carries ``N(0, sigma^2 clip^2)`` that the
server cannot remove; clients count equally (a sample-weighted mean would let one large
client's update move the model further than ``clip``), and the loss is not released.
"""

from __future__ import annotations

import math
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

from barid.federated.accountant import DEFAULT_DELTA, epsilon_exact
from barid.federated.dataset import ClientData
from barid.federated.model import (
    BYTES_PER_WEIGHT,
    MLPConfig,
    Params,
    fingerprint,
    flatten,
    init_params,
    train,
    unflatten,
    wire_bytes,
)
from barid.federated.secagg import SecureAggregator

__all__ = [
    "FedConfig",
    "Participation",
    "PrivacyConfig",
    "RoundRecord",
    "fine_tune",
    "run_centralised",
    "run_federated",
    "run_local",
]

F64 = npt.NDArray[np.float64]
NOISE_STREAM = 7
"""Seed component that keeps a client's DP noise apart from its training randomness."""


@dataclass(frozen=True, slots=True)
class PrivacyConfig:
    """How a round's updates reach the server, and with what differential privacy.

    ``clip`` None means no clipping and no DP (sample-weighted FedAvg). With ``clip`` set,
    ``noise_multiplier`` 0 clips without noise (DP-FedAvg's weighting and clipping alone, epsilon
    infinite); above 0 it is client-level DP-FedAvg at that noise multiplier.
    """

    secure_aggregation: bool = True
    clip: float | None = None
    noise_multiplier: float = 0.0
    delta: float = DEFAULT_DELTA

    def __post_init__(self) -> None:
        if self.clip is not None and self.clip <= 0:
            msg = f"clip must be positive, got {self.clip}"
            raise ValueError(msg)
        if self.noise_multiplier < 0 or (self.noise_multiplier > 0 and self.clip is None):
            msg = "noise needs a clip norm (it is calibrated to it) and a non-negative multiplier"
            raise ValueError(msg)

    @property
    def dp(self) -> bool:
        return self.clip is not None

    def epsilon(self, rounds: int) -> float | None:
        """Cumulative epsilon after ``rounds`` rounds at ``delta``; None without a DP guarantee."""
        if not self.dp or self.noise_multiplier == 0:
            return None
        return epsilon_exact(self.noise_multiplier, rounds, self.delta)


@dataclass(frozen=True, slots=True)
class FedConfig:
    rounds: int = 100
    local_steps: int = 20
    mu: float = 0.0
    fine_tune_steps: int = 300
    fine_tune_lr: float = 0.005
    mlp: MLPConfig = field(default_factory=MLPConfig)
    privacy: PrivacyConfig = field(default_factory=PrivacyConfig)


@dataclass(frozen=True, slots=True)
class Participation:
    """A client's part in a round, as the server sees it.

    Under secure aggregation the server sees no client's loss or update norm: both are None.
    """

    client: str
    n_samples: int
    local_loss: float | None = None
    update_norm: float | None = None


@dataclass(frozen=True, slots=True)
class RoundRecord:
    """One aggregation round, as the federation store records it."""

    strategy: str
    cluster: int | None
    round: int
    participants: tuple[Participation, ...]
    weights_sha256: str
    bytes_down: int
    bytes_up: int
    params: Params = field(repr=False)
    train_loss: float | None = None
    """Sample-weighted mean local loss, from the aggregate; None under DP (not released)."""
    secure_aggregation: bool = True
    clip: float | None = None
    noise_multiplier: float = 0.0
    epsilon: float | None = None
    """Cumulative epsilon at ``delta`` after this round; None without a DP guarantee."""
    delta: float | None = None
    variant: str | None = None
    """Separates runs of one strategy with different settings (a DP-FedAvg noise level)."""
    n_diverged: int = 0
    """Clients whose local training gave non-finite weights and who sent a zero update instead.
    A simulation diagnostic: the server cannot see it, and the store does not record it."""


Recorder = Callable[[RoundRecord], None]


def _sampler(
    client: ClientData,
) -> Callable[[np.random.Generator, int], tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]]:
    cells = client.train.cells

    def sample(
        rng: np.random.Generator, size: int
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        return client.rows(client.train, cells[rng.integers(0, cells.shape[0], size)])

    return sample


def _pooled_sampler(
    clients: Sequence[ClientData],
) -> Callable[[np.random.Generator, int], tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]]:
    counts = np.array([c.n_samples for c in clients], dtype=float)
    share = counts / counts.sum()
    samplers = [_sampler(c) for c in clients]

    def sample(
        rng: np.random.Generator, size: int
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        per_client = rng.multinomial(size, share)
        parts = [samplers[i](rng, int(n)) for i, n in enumerate(per_client) if n]
        return np.vstack([p[0] for p in parts]), np.concatenate([p[1] for p in parts])

    return sample


def _stable(name: str) -> int:
    """A process-independent integer for seeding (``hash()`` of a str changes per process)."""
    return zlib.crc32(name.encode())


def _n_inputs(clients: Sequence[ClientData]) -> int:
    first = clients[0]
    return first.train.hours.shape[1] + first.meter_x.shape[1]


def initial_model(clients: Sequence[ClientData], config: FedConfig, seed: int) -> Params:
    return init_params(_n_inputs(clients), config.mlp, np.random.default_rng([seed, 0]))


def run_federated(
    clients: Sequence[ClientData],
    config: FedConfig,
    seed: int,
    *,
    strategy: str,
    cluster: int | None = None,
    recorder: Recorder | None = None,
) -> Params:
    """FedAvg (``config.mu == 0``) or FedProx over ``clients``; returns the final global model.

    With ``config.privacy.clip`` set it is DP-FedAvg (see the module docstring). The server
    only ever handles the aggregate: :func:`_client_payload` is all a client sends.
    """
    privacy = config.privacy
    global_model = initial_model(clients, config, seed)
    samplers = [_sampler(c) for c in clients]
    salt = 0 if cluster is None else cluster + 1
    total_samples = sum(c.n_samples for c in clients)
    ids = [c.id for c in clients]
    aggregator = SecureAggregator(ids) if privacy.secure_aggregation and len(clients) > 1 else None
    for rnd in range(1, config.rounds + 1):
        payloads: dict[str, F64] = {}
        participation: list[Participation] = []
        start = flatten(global_model)
        diverged = 0
        for k, (client, sample) in enumerate(zip(clients, samplers, strict=True)):
            rng = np.random.default_rng([seed, rnd, k, salt])
            with np.errstate(over="ignore", invalid="ignore"):
                local, loss = train(
                    global_model,
                    sample,
                    config.local_steps,
                    config.mlp,
                    rng,
                    anchor=global_model,
                    mu=config.mu,
                )
            update = flatten(local) - start
            if not (np.all(np.isfinite(update)) and math.isfinite(loss)):
                # Local training blew up (it does from a model drowned in DP noise): the client
                # sends no change, which has norm 0, inside any clip bound, so DP is unaffected.
                update, loss, diverged = np.zeros_like(update), 0.0, diverged + 1
            noise_rng = np.random.default_rng([seed, rnd, k, salt, NOISE_STREAM])
            payloads[client.id] = _client_payload(
                update,
                loss,
                weight=client.n_samples / total_samples,
                n_clients=len(clients),
                privacy=privacy,
                noise_rng=noise_rng,
            )
            seen = aggregator is None  # without secure aggregation the server sees each update
            participation.append(
                Participation(
                    client.id,
                    client.n_samples,
                    loss if seen and not privacy.dp else None,
                    float(np.linalg.norm(update)) if seen else None,
                )
            )
        total = (
            aggregator.round(payloads) if aggregator is not None else np.sum(list(payloads.values()), axis=0)
        )
        if privacy.dp:
            step, train_loss = total / len(clients), None
        else:
            step, train_loss = total[:-1], float(total[-1])
        global_model = unflatten(start + step, global_model)
        if recorder is not None:
            size = wire_bytes(global_model)
            epsilon = privacy.epsilon(rnd)
            recorder(
                RoundRecord(
                    strategy=strategy,
                    cluster=cluster,
                    round=rnd,
                    participants=tuple(participation),
                    weights_sha256=fingerprint(global_model),
                    bytes_down=size * len(clients),
                    bytes_up=(size + (0 if privacy.dp else BYTES_PER_WEIGHT)) * len(clients),
                    params=global_model,
                    train_loss=train_loss,
                    secure_aggregation=aggregator is not None,
                    clip=privacy.clip,
                    noise_multiplier=privacy.noise_multiplier,
                    epsilon=epsilon,
                    delta=privacy.delta if epsilon is not None else None,
                    n_diverged=diverged,
                )
            )
    return global_model


def _client_payload(
    update: F64,
    loss: float,
    *,
    weight: float,
    n_clients: int,
    privacy: PrivacyConfig,
    noise_rng: np.random.Generator,
) -> F64:
    """What one client puts into the (secure) sum.

    Without DP: its update and its loss, both weighted by its share of the federation's
    samples, so the sum is FedAvg's step and the federation's mean loss. With DP: its update
    clipped to norm ``clip``, plus its share of the noise; the server divides by ``n``.
    """
    if privacy.clip is None:
        return np.append(weight * update, weight * loss)
    norm = float(np.linalg.norm(update))
    clipped = update * min(1.0, privacy.clip / norm) if norm > 0 else update
    if privacy.noise_multiplier == 0:
        return clipped
    share = privacy.noise_multiplier * privacy.clip / math.sqrt(n_clients)
    return clipped + noise_rng.normal(0.0, share, clipped.size)


def run_local(client: ClientData, config: FedConfig, seed: int, n_inputs: int) -> Params:
    """A client training alone for the same number of steps it would spend in federation."""
    start = init_params(n_inputs, config.mlp, np.random.default_rng([seed, 0]))
    rng = np.random.default_rng([seed, 1, _stable(client.id)])
    model, _ = train(start, _sampler(client), config.rounds * config.local_steps, config.mlp, rng)
    return model


def run_centralised(clients: Sequence[ClientData], config: FedConfig, seed: int) -> Params:
    """The pooled-data reference: every client's rows in one place (not achievable in practice)."""
    start = initial_model(clients, config, seed)
    steps = config.rounds * config.local_steps * len(clients)
    model, _ = train(start, _pooled_sampler(clients), steps, config.mlp, np.random.default_rng([seed, 2]))
    return model


def fine_tune(model: Params, client: ClientData, config: FedConfig, seed: int) -> Params:
    """Personalise a shared model on one client's own training data."""
    rng = np.random.default_rng([seed, 3, _stable(client.id)])
    tuned, _ = train(
        model, _sampler(client), config.fine_tune_steps, config.mlp, rng, learning_rate=config.fine_tune_lr
    )
    return tuned
