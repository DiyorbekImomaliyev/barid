"""A small numpy MLP whose weights can be averaged: the federated forecaster.

Two hidden ReLU layers trained with momentum SGD on mean squared error. Gradient-boosted trees
forecast tabular load better (they are the pooled upper bound in the experiment), but trees
have no clean parameter average; a fixed-shape MLP does, which is what FedAvg needs.

FedProx (Li et al., 2020) adds ``mu / 2 * ||w - w_global||^2`` to each client's loss, which
pulls local updates towards the round's global model when clients' data disagree.

Everything is deterministic given the caller's ``numpy.random.Generator``.
"""

from __future__ import annotations

import hashlib
import itertools
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

__all__ = [
    "MLPConfig",
    "Params",
    "average",
    "fingerprint",
    "flatten",
    "init_params",
    "loss_and_grad",
    "n_params",
    "predict",
    "train",
    "unflatten",
    "wire_bytes",
]

F64 = npt.NDArray[np.float64]
Params = list[F64]
"""[W1, b1, W2, b2, ..., W_out, b_out]."""
Sampler = Callable[[np.random.Generator, int], tuple[npt.NDArray[np.floating], npt.NDArray[np.floating]]]

BYTES_PER_WEIGHT = 8
"""Weights travel as float64, exactly as they are stored."""


@dataclass(frozen=True, slots=True)
class MLPConfig:
    hidden: tuple[int, ...] = (64, 32)
    learning_rate: float = 0.02
    momentum: float = 0.9
    batch_size: int = 256


def init_params(n_inputs: int, config: MLPConfig, rng: np.random.Generator) -> Params:
    """He-normal weights, zero biases."""
    sizes = [n_inputs, *config.hidden, 1]
    params: Params = []
    for fan_in, fan_out in itertools.pairwise(sizes):
        params.append(rng.normal(0.0, np.sqrt(2.0 / fan_in), (fan_in, fan_out)))
        params.append(np.zeros(fan_out))
    return params


def _forward(params: Params, x: F64) -> tuple[F64, list[F64]]:
    activations = [x]
    h = x
    n_layers = len(params) // 2
    for layer in range(n_layers):
        z = h @ params[2 * layer] + params[2 * layer + 1]
        h = np.maximum(z, 0.0) if layer < n_layers - 1 else z
        activations.append(h)
    return h[:, 0], activations


def predict(params: Params, x: npt.ArrayLike) -> F64:
    """Predictions for rows of ``x``; rows containing NaN give NaN."""
    features = np.asarray(x, dtype=np.float64)
    out = np.full(features.shape[0], np.nan)
    valid = np.isfinite(features).all(axis=1)
    if valid.any():
        out[valid] = _forward(params, features[valid])[0]
    return out


def loss_and_grad(
    params: Params,
    x: npt.ArrayLike,
    y: npt.ArrayLike,
    *,
    anchor: Params | None = None,
    mu: float = 0.0,
) -> tuple[float, Params]:
    """Mean squared error (plus the FedProx term when ``mu > 0``) and its gradient."""
    features = np.asarray(x, dtype=np.float64)
    target = np.asarray(y, dtype=np.float64)
    out, activations = _forward(params, features)
    residual = out - target
    loss = float(np.mean(residual**2))
    delta = (2.0 / target.size) * residual[:, None]
    grads: Params = [np.empty(0)] * len(params)
    for layer in range(len(params) // 2 - 1, -1, -1):
        grads[2 * layer] = activations[layer].T @ delta
        grads[2 * layer + 1] = delta.sum(axis=0)
        if layer:
            delta = (delta @ params[2 * layer].T) * (activations[layer] > 0)
    if mu > 0 and anchor is not None:
        loss += 0.5 * mu * sum(float(np.sum((w - a) ** 2)) for w, a in zip(params, anchor, strict=True))
        grads = [g + mu * (w - a) for g, w, a in zip(grads, params, anchor, strict=True)]
    return loss, grads


def train(
    params: Params,
    sample: Sampler,
    steps: int,
    config: MLPConfig,
    rng: np.random.Generator,
    *,
    anchor: Params | None = None,
    mu: float = 0.0,
    learning_rate: float | None = None,
) -> tuple[Params, float]:
    """Run ``steps`` steps of SGD with momentum from ``params`` (fresh momentum each call).

    Returns the new parameters and the mean training loss over the steps. Fresh optimiser
    state per call is how stateless federated clients behave: nothing persists between
    rounds except the global weights.

    Plain (momentum) SGD rather than Adam, deliberately: Adam's per-coordinate normalisation
    makes each client's update roughly sign-like, so the FedAvg average stops being a
    sample-weighted gradient step and converges to a different, biased point. On BDG2 that
    left the global model 15-50 % off in mean load per client while the pooled model was
    unbiased. Adaptive steps belong at the server if anywhere (Reddi et al., 2021).
    """
    lr = config.learning_rate if learning_rate is None else learning_rate
    current = [p.copy() for p in params]
    velocity = [np.zeros_like(p) for p in params]
    total = 0.0
    for _ in range(steps):
        x, y = sample(rng, config.batch_size)
        loss, grads = loss_and_grad(current, x, y, anchor=anchor, mu=mu)
        total += loss
        for i, g in enumerate(grads):
            velocity[i] = config.momentum * velocity[i] + g
            current[i] -= lr * velocity[i]
    return current, total / max(steps, 1)


def average(models: Sequence[Params], weights: Sequence[float]) -> Params:
    """Weighted parameter average (FedAvg aggregation)."""
    w = np.asarray(weights, dtype=float)
    if w.size != len(models) or w.size == 0 or np.any(w < 0) or w.sum() == 0:
        msg = "need one non-negative weight per model, not all zero"
        raise ValueError(msg)
    w = w / w.sum()
    return [
        sum((wi * m[i] for wi, m in zip(w, models, strict=True)), np.zeros_like(models[0][i]))
        for i in range(len(models[0]))
    ]


def n_params(params: Params) -> int:
    return int(sum(p.size for p in params))


def wire_bytes(params: Params) -> int:
    """Size of one model transfer."""
    return n_params(params) * BYTES_PER_WEIGHT


def fingerprint(params: Params) -> str:
    """SHA-256 of the weights, so a model version in the graph can be tied to exact bytes."""
    digest = hashlib.sha256()
    for p in params:
        digest.update(np.ascontiguousarray(p, dtype=np.float64).tobytes())
    return digest.hexdigest()


def flatten(params: Params) -> F64:
    return np.concatenate([p.ravel() for p in params])


def unflatten(vector: F64, like: Params) -> Params:
    """The inverse of :func:`flatten`: ``vector`` cut into arrays shaped like ``like``."""
    if vector.size != n_params(like):
        msg = f"{vector.size} numbers cannot fill a model of {n_params(like)} parameters"
        raise ValueError(msg)
    out: Params = []
    offset = 0
    for p in like:
        out.append(np.asarray(vector[offset : offset + p.size], dtype=np.float64).reshape(p.shape).copy())
        offset += p.size
    return out
