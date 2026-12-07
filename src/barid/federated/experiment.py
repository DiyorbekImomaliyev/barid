"""The federated forecasting experiment on seven BDG2 clients.

Two questions, answered with the same features, model and training budget:

1. **Temporal split** (train 2016, test 2017): how do local-only, centralised (MLP and
   LightGBM), FedAvg, FedProx and clustered FedAvg compare, with and without personalised
   fine-tuning on top?
2. **Cold start** (leave one site out): a site with no load history joins; each of its
   clients gets the model of the cluster whose members' graph signatures are nearest to its
   own, looked up with vector search in a federation store. Is that better than the one
   global model? Both clients of a split site (Fox, Bull) are held out together, so no
   building at the newcomer's site, and none of its weather, helps train what it receives.

A third question, what client-level differential privacy costs, is answered by
:mod:`barid.federated.privacy` on the same clients and folds.

Every MLP method runs once per seed; the reported spread is across seeds. FedProx's ``mu``
is chosen on the last two months of 2016 (never on 2017), and the clusters come from graph
signatures alone. Only seed 0's temporal runs are written to the federation store.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace

import numpy as np
import numpy.typing as npt

from barid.catalog import Catalog
from barid.data.bdg2 import client as spec_of
from barid.federated.dataset import ClientData
from barid.federated.evaluation import ClientScore, Predictor, score_client
from barid.federated.federation import ClientRecord, ModelRecord, write_federation
from barid.federated.gbm import GBMConfig, fit_gbm
from barid.federated.model import BYTES_PER_WEIGHT, Params, fingerprint, n_params, predict, wire_bytes
from barid.federated.privacy import PrivacyOutcome, PrivacyStudy, run_privacy_study, site_folds
from barid.federated.signature import REPO_ROOT, Standardiser, cluster
from barid.federated.strategies import (
    FedConfig,
    RoundRecord,
    fine_tune,
    run_centralised,
    run_federated,
    run_local,
)
from barid.store import open_store

__all__ = ["METHODS", "ExperimentConfig", "Outcome", "run_experiment"]

F64 = npt.NDArray[np.float64]

METHODS = (
    "local_mlp",
    "local_lgbm",
    "central_mlp",
    "central_lgbm",
    "fedavg",
    "fedprox",
    "clustered_fedavg",
    "fedavg_ft",
    "clustered_ft",
)
COLD_START_METHODS = ("fedavg", "clustered_by_signature", "central_mlp", "central_lgbm")


@dataclass(frozen=True, slots=True)
class ExperimentConfig:
    seeds: tuple[int, ...] = (0, 1, 2, 3, 4)
    fed: FedConfig = field(default_factory=FedConfig)
    gbm: GBMConfig = field(default_factory=GBMConfig)
    cold_start_gbm: GBMConfig = field(default_factory=lambda: GBMConfig(row_fraction=0.25))
    """LightGBM in the leave-one-site-out fits uses a quarter of the rows, to bound run time."""
    n_clusters: int = 3
    mu_grid: tuple[float, ...] = (0.001, 0.01, 0.1, 1.0)
    validation_months: int = 2
    curve_every: int = 5
    cold_start: bool = True
    privacy: PrivacyStudy | None = field(default_factory=PrivacyStudy)
    """The differential-privacy study; None skips it."""


@dataclass(slots=True)
class Outcome:
    """Everything the report needs."""

    scores: dict[str, dict[int, dict[str, ClientScore]]] = field(default_factory=dict)
    cold_start: dict[str, dict[int, ClientScore]] = field(default_factory=dict)
    cold_start_matches: dict[str, dict[int, dict[str, object]]] = field(default_factory=dict)
    curves: dict[str, dict[int, dict[int, float]]] = field(default_factory=dict)
    """strategy -> seed -> round -> mean client CV(RMSE) % of the shared model(s) on the test year."""
    mu_validation: dict[float, float] = field(default_factory=dict)
    mu: float = 0.0
    clusters: dict[str, int] = field(default_factory=dict)
    signatures: dict[str, F64] = field(default_factory=dict)
    standardiser: Standardiser | None = None
    rounds: list[RoundRecord] = field(default_factory=list)
    final_models: dict[str, Params] = field(default_factory=dict)
    model_bytes: int = 0
    n_params: int = 0
    data_variant: str = ""
    """BDG2 variant the experiment ran on (``zenodo-v1.0`` for anything committed)."""
    privacy: PrivacyOutcome | None = None
    signature_check: dict[str, object] = field(default_factory=dict)
    """What taking CDD18 from the training year only changed (filled by ``barid federated run``)."""


Log = Callable[[str], None]


def _quiet(_: str) -> None:
    return None


def _mlp(params: Params) -> Predictor:
    return lambda rows: predict(params, rows)


class _Curve:
    """Mean client CV(RMSE), the headline metric, of the evolving shared model(s) on the test year.

    Each client's figure is the median over its meters, so a few extreme test hours (one Fox
    meter reads 300 times its 2016 mean for a few hours) cannot swamp the curve the way a
    pooled squared error would.
    """

    def __init__(self, clients: Sequence[ClientData]) -> None:
        self.clients = {c.id: c for c in clients}

    def cv(self, params: Params, members: Sequence[str]) -> dict[str, float]:
        return {m: score_client(self.clients[m], _mlp(params)).summary()["cv_rmse"] for m in members}


def _select_mu(
    clients: Sequence[ClientData], config: ExperimentConfig, log: Log
) -> tuple[float, dict[float, float]]:
    """FedProx mu by validation loss on the last months of the training year (seed 0)."""
    split = [c.holdout(config.validation_months) for c in clients]
    losses: dict[float, float] = {}
    validation = [c.rows(c.test, c.test.cells) for c in split]
    n = sum(y.size for _, y in validation)
    for mu in config.mu_grid:
        model = run_federated(split, replace(config.fed, mu=mu), 0, strategy="fedprox")
        losses[mu] = sum(float(np.sum((predict(model, x) - y) ** 2)) for x, y in validation) / n
        log(f"  fedprox mu={mu:g}: validation MSE {losses[mu]:.4f}")
    return min(losses, key=lambda m: losses[m]), losses


def _clustered(
    clients: Sequence[ClientData],
    clusters: Mapping[str, int],
    fed: FedConfig,
    seed: int,
    on_round: Callable[[RoundRecord], None] | None,
) -> dict[int, Params]:
    models: dict[int, Params] = {}
    for label in sorted(set(clusters.values())):
        members = [c for c in clients if clusters[c.id] == label]
        models[label] = run_federated(
            members, fed, seed, strategy="clustered_fedavg", cluster=label, recorder=on_round
        )
    return models


def _temporal_seed(
    clients: Sequence[ClientData],
    config: ExperimentConfig,
    seed: int,
    *,
    outcome: Outcome,
    curve: _Curve,
    log: Log,
) -> None:
    fed = config.fed
    n_in = clients[0].train.hours.shape[1] + clients[0].meter_x.shape[1]
    ids = [c.id for c in clients]
    curves: dict[str, dict[int, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))

    def recorder(record: RoundRecord) -> None:
        if seed == config.seeds[0]:
            outcome.rounds.append(record)
        if record.round % config.curve_every == 0 or record.round == fed.rounds:
            members = (
                ids if record.cluster is None else [i for i in ids if outcome.clusters[i] == record.cluster]
            )
            curves[record.strategy][record.round].update(curve.cv(record.params, members))

    predictors: dict[str, dict[str, Predictor]] = {}
    fedavg = run_federated(clients, fed, seed, strategy="fedavg", recorder=recorder)
    fedprox = run_federated(clients, replace(fed, mu=outcome.mu), seed, strategy="fedprox", recorder=recorder)
    cluster_models = _clustered(clients, outcome.clusters, fed, seed, recorder)
    central = run_centralised(clients, fed, seed)
    predictors["fedavg"] = dict.fromkeys(ids, _mlp(fedavg))
    predictors["fedprox"] = dict.fromkeys(ids, _mlp(fedprox))
    predictors["clustered_fedavg"] = {c.id: _mlp(cluster_models[outcome.clusters[c.id]]) for c in clients}
    predictors["central_mlp"] = dict.fromkeys(ids, _mlp(central))
    local = {c.id: run_local(c, fed, seed, n_in) for c in clients}
    predictors["local_mlp"] = {i: _mlp(m) for i, m in local.items()}
    fedavg_ft = {c.id: fine_tune(fedavg, c, fed, seed) for c in clients}
    clustered_ft = {c.id: fine_tune(cluster_models[outcome.clusters[c.id]], c, fed, seed) for c in clients}
    predictors["fedavg_ft"] = {i: _mlp(m) for i, m in fedavg_ft.items()}
    predictors["clustered_ft"] = {i: _mlp(m) for i, m in clustered_ft.items()}
    log(f"  seed {seed}: MLP strategies trained; fitting LightGBM")
    central_gbm = fit_gbm(clients, config.gbm, seed)
    predictors["central_lgbm"] = dict.fromkeys(ids, central_gbm)
    predictors["local_lgbm"] = {c.id: fit_gbm([c], config.gbm, seed) for c in clients}
    for method in METHODS:
        outcome.scores.setdefault(method, {})[seed] = {
            c.id: score_client(c, predictors[method][c.id]) for c in clients
        }
    curves["central_mlp"][fed.rounds].update(curve.cv(central, ids))
    for strategy, by_round in curves.items():
        target = outcome.curves.setdefault(strategy, {}).setdefault(seed, {})
        for rnd, parts in by_round.items():
            target[rnd] = float(np.mean(list(parts.values())))
    if seed == config.seeds[0]:
        outcome.final_models.update({f"clustered_fedavg/c{k}": m for k, m in cluster_models.items()})
        outcome.final_models.update(
            {f"clustered_fedavg/personalised/{i}": m for i, m in clustered_ft.items()}
        )
        outcome.final_models["fedavg"] = fedavg
        outcome.final_models["fedprox"] = fedprox
        outcome.final_models["central_mlp"] = central
        outcome.model_bytes = wire_bytes(fedavg)
        outcome.n_params = n_params(fedavg)


@dataclass(frozen=True, slots=True)
class _Fold:
    """One leave-one-site-out fold: the members, their signatures and cluster models."""

    train: list[ClientData]
    standardiser: Standardiser
    standardised: dict[str, F64]
    clusters: dict[str, int]
    cluster_models: dict[int, Params]


def _cold_start_fold(
    clients: Sequence[ClientData],
    held_out: Sequence[ClientData],
    outcome: Outcome,
    config: ExperimentConfig,
    seed: int,
) -> None:
    """Train without ``held_out`` (one site's clients), then forecast each of them cold."""
    held = {c.id for c in held_out}
    train = [c for c in clients if c.id not in held]
    standardiser = Standardiser.fit([outcome.signatures[c.id] for c in train])
    standardised = {c.id: standardiser(outcome.signatures[c.id]) for c in train}
    clusters = cluster(standardised, config.n_clusters)
    fold = _Fold(
        train, standardiser, standardised, clusters, _clustered(train, clusters, config.fed, seed, None)
    )
    fedavg = _mlp(run_federated(train, config.fed, seed, strategy="fedavg"))
    central = _mlp(run_centralised(train, config.fed, seed))
    central_gbm = fit_gbm(train, config.cold_start_gbm, seed)
    for newcomer in held_out:
        match = _nearest_cluster(fold, outcome.signatures, newcomer, config.n_clusters)
        scores = {
            "fedavg": score_client(newcomer, fedavg),
            "clustered_by_signature": score_client(
                newcomer, _mlp(fold.cluster_models[int(str(match["cluster"]))])
            ),
            "central_mlp": score_client(newcomer, central),
            "central_lgbm": score_client(newcomer, central_gbm),
        }
        for method, score in scores.items():
            outcome.cold_start.setdefault(f"{newcomer.id}:{method}", {})[seed] = score
        outcome.cold_start_matches.setdefault(newcomer.id, {})[seed] = match


def _nearest_cluster(
    fold: _Fold, signatures: Mapping[str, F64], held_out: ClientData, n_clusters: int
) -> dict[str, object]:
    """Ask a federation store (in memory, this fold's members only) for the nearest cluster.

    The newcomer computes its signature in its own store and standardises it with the
    federation's published mean and scale; the store answers with vector search
    (``fl_similar_clients``). Nothing about the newcomer is written to the federation.
    """
    db = open_store(":memory:")
    models = [
        ModelRecord(
            id=f"fold/c{k}",
            kind="cluster",
            strategy="clustered_fedavg",
            weights_sha256=fingerprint(m),
            n_params=n_params(m),
            derived_from=None,
        )
        for k, m in fold.cluster_models.items()
    ]
    records = [
        _client_record(c, signatures[c.id], fold.standardised[c.id], fold.clusters[c.id]) for c in fold.train
    ]
    write_federation(
        db,
        federation_id="fold",
        standardiser=fold.standardiser,
        n_clusters=n_clusters,
        clients=records,
        rounds=[],
        n_params=models[0].n_params,
        models=models,
        uses={c.id: f"fold/c{fold.clusters[c.id]}" for c in fold.train},
    )
    query = Catalog.load(REPO_ROOT / "queries").get("fl_similar_clients")
    signature = fold.standardiser(signatures[held_out.id])
    row = db.execute(query.statement, {"signature": signature.tolist(), "k": 1}).fetchall()[0]
    db.close()
    return {"nearest": row["client"], "cluster": row["cluster"], "score": round(float(row["score"]), 4)}


def _client_record(client: ClientData, raw: F64, standardised: F64, label: int) -> ClientRecord:
    spec = spec_of(client.id)
    return ClientRecord(
        id=client.id,
        site=spec.site,
        climate=spec.climate,
        role=spec.role,
        n_meters=len(client.meters),
        n_samples=client.n_samples,
        signature_raw=raw,
        signature=standardised,
        cluster=label,
    )


def run_experiment(
    clients: Sequence[ClientData],
    signatures: Mapping[str, F64],
    config: ExperimentConfig,
    log: Log = _quiet,
) -> Outcome:
    """Run both experiments. ``signatures`` are the raw graph signatures read from each store."""
    outcome = Outcome(signatures=dict(signatures))
    outcome.standardiser = Standardiser.fit([signatures[c.id] for c in clients])
    standardised = {c.id: outcome.standardiser(signatures[c.id]) for c in clients}
    outcome.clusters = cluster(standardised, config.n_clusters)
    log(f"clusters from graph signatures: {outcome.clusters}")
    outcome.mu, outcome.mu_validation = _select_mu(clients, config, log)
    log(f"fedprox mu = {outcome.mu:g}")
    curve = _Curve(clients)
    for seed in config.seeds:
        _temporal_seed(clients, config, seed, outcome=outcome, curve=curve, log=log)
        log(f"temporal split: seed {seed} done")
    if config.cold_start:
        for site, held_out in site_folds(clients):
            for seed in config.seeds:
                _cold_start_fold(clients, held_out, outcome, config, seed)
            log(f"cold start: site {site} done")
    if config.privacy is not None:
        outcome.privacy = run_privacy_study(clients, config.fed, config.privacy, log=log)
    return outcome


def client_records(clients: Sequence[ClientData], outcome: Outcome) -> list[ClientRecord]:
    """Federation-store records for the temporal-split clients."""
    standardiser = outcome.standardiser
    if standardiser is None:
        msg = "run_experiment has not fitted a standardiser yet"
        raise ValueError(msg)
    return [
        _client_record(
            c, outcome.signatures[c.id], standardiser(outcome.signatures[c.id]), outcome.clusters[c.id]
        )
        for c in clients
    ]


def raw_upload_bytes(clients: Sequence[ClientData]) -> int:
    """What centralising would ship: every training-year meter reading as float64 (a lower bound)."""
    return sum(c.n_samples for c in clients) * BYTES_PER_WEIGHT
