"""Training strategies: local-only, centralised, FedAvg, FedProx, clustered FedAvg, fine-tuning.

Every strategy gets the same budget of gradient samples, so differences come from where the
data may go, not from how long a model trained:

* federated: ``rounds`` rounds of ``local_steps`` momentum-SGD steps per client per round;
* local-only: each client alone for ``rounds * local_steps`` steps;
* centralised: one model on the pooled data for ``rounds * local_steps * n_clients`` steps.

Client randomness is seeded from (seed, round, client), so results do not depend on the
order clients are visited in. FedAvg weights clients by their number of training samples
(McMahan et al., 2017).
"""

from __future__ import annotations

import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

from barid.federated.dataset import ClientData
from barid.federated.model import MLPConfig, Params, average, fingerprint, init_params, train, wire_bytes

__all__ = [
    "FedConfig",
    "Participation",
    "RoundRecord",
    "fine_tune",
    "run_centralised",
    "run_federated",
    "run_local",
]


@dataclass(frozen=True, slots=True)
class FedConfig:
    rounds: int = 100
    local_steps: int = 20
    mu: float = 0.0
    fine_tune_steps: int = 300
    fine_tune_lr: float = 0.005
    mlp: MLPConfig = field(default_factory=MLPConfig)


@dataclass(frozen=True, slots=True)
class Participation:
    client: str
    n_samples: int
    local_loss: float
    update_norm: float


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
    """FedAvg (``config.mu == 0``) or FedProx over ``clients``; returns the final global model."""
    global_model = initial_model(clients, config, seed)
    samplers = [_sampler(c) for c in clients]
    salt = 0 if cluster is None else cluster + 1
    for rnd in range(1, config.rounds + 1):
        updates: list[Params] = []
        participation: list[Participation] = []
        for k, (client, sample) in enumerate(zip(clients, samplers, strict=True)):
            rng = np.random.default_rng([seed, rnd, k, salt])
            local, loss = train(
                global_model, sample, config.local_steps, config.mlp, rng, anchor=global_model, mu=config.mu
            )
            updates.append(local)
            norm = float(np.sqrt(sum(np.sum((a - b) ** 2) for a, b in zip(local, global_model, strict=True))))
            participation.append(Participation(client.id, client.n_samples, loss, norm))
        global_model = average(updates, [c.n_samples for c in clients])
        if recorder is not None:
            size = wire_bytes(global_model)
            recorder(
                RoundRecord(
                    strategy=strategy,
                    cluster=cluster,
                    round=rnd,
                    participants=tuple(participation),
                    weights_sha256=fingerprint(global_model),
                    bytes_down=size * len(clients),
                    bytes_up=size * len(clients),
                    params=global_model,
                )
            )
    return global_model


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
