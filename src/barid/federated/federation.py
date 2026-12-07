"""The federation store: who trained what, when, from what, and who uses it.

The federation store holds no data and no weights, only provenance (ADR-001):

* ``Federation``: the signature definition and the standardiser every client applies;
* ``Client``: a participant, with its standardised signature (vector-indexed) and cluster;
* ``FedRound``: one aggregation, ``INCLUDED`` each participating client with its sample
  count (and, only where secure aggregation was off, its local loss and update norm), and
  the round's privacy: ``secagg``, ``sigma``, ``clip``, cumulative ``epsilon`` at ``delta``;
* ``ModelVersion``: the model a round produced (``TRAINED_IN`` it, ``DERIVED_FROM`` the
  previous version), with the same privacy properties, plus personalised models derived
  from a final version. Metrics are properties; weights stay outside the graph, identified
  by their SHA-256;
* ``USES_MODEL``: the model each client deploys; ``SIMILAR_TO {score}``: nearest clients by
  signature, computed in Cypher from the stored vectors.

That is enough to answer the questions provenance exists for: how a deployed model came to
be, which models and clients a bad update in round R contaminated, and which cluster a new
client should start from.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import numpy.typing as npt
import relate

from barid.federated.signature import SIGNATURE_FEATURES, Standardiser
from barid.federated.strategies import Participation, RoundRecord
from barid.schema import Label, Rel
from barid.store import merge_nodes, merge_relationships, transaction

__all__ = ["ClientRecord", "ModelRecord", "round_scope", "write_federation"]

F64 = npt.NDArray[np.float64]
SIGNATURE_INDEX = "client_signature"


@dataclass(frozen=True, slots=True)
class ClientRecord:
    id: str
    site: str
    climate: str
    role: str
    n_meters: int
    n_samples: int
    signature_raw: F64
    signature: F64
    cluster: int


@dataclass(frozen=True, slots=True)
class ModelRecord:
    """A model version not produced by an aggregation round (e.g. a personalised model)."""

    id: str
    kind: str
    strategy: str
    weights_sha256: str
    n_params: int
    derived_from: str | None
    owner: str | None = None
    metrics: Mapping[str, float] = field(default_factory=dict[str, float])


def round_scope(strategy: str, cluster: int | None, variant: str | None = None) -> str:
    scope = strategy if variant is None else f"{strategy}/{variant}"
    return scope if cluster is None else f"{scope}/c{cluster}"


def model_id(scope: str, rnd: int) -> str:
    return f"{scope}/v{rnd:03d}"


def _privacy(r: RoundRecord) -> dict[str, Any]:
    """The round's privacy, under the property names the graph type declares on ModelVersion.

    ``secagg``: the server saw only the sum; ``sigma``: noise multiplier (0 without DP);
    ``clip``: clip norm (absent without clipping); ``epsilon`` and ``delta``: the cumulative
    guarantee after this round (absent: no differential-privacy guarantee).
    """
    return {
        "secagg": r.secure_aggregation,
        "sigma": float(r.noise_multiplier),
        "clip": None if r.clip is None else round(r.clip, 6),
        "epsilon": None if r.epsilon is None else round(r.epsilon, 4),
        "delta": r.delta,
    }


def _round_rows(
    rounds: Sequence[RoundRecord], n_params: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    round_rows: list[dict[str, Any]] = []
    model_rows: list[dict[str, Any]] = []
    for r in rounds:
        scope = round_scope(r.strategy, r.cluster, r.variant)
        privacy = _privacy(r)
        round_rows.append(
            {
                "id": f"{scope}/round-{r.round:03d}",
                "round": r.round,
                "strategy": r.strategy,
                "variant": r.variant,
                "cluster": r.cluster,
                "n_clients": len(r.participants),
                "bytes_down": r.bytes_down,
                "bytes_up": r.bytes_up,
                "train_loss": None if r.train_loss is None else round(r.train_loss, 6),
                **privacy,
            }
        )
        model_rows.append(
            {
                "id": model_id(scope, r.round),
                "kind": "global" if r.cluster is None else "cluster",
                "strategy": r.strategy,
                "variant": r.variant,
                "cluster": r.cluster,
                "round": r.round,
                "weights_sha256": r.weights_sha256,
                "n_params": n_params,
                **privacy,
            }
        )
    return round_rows, model_rows


def write_federation(
    db: relate.Connection,
    *,
    federation_id: str,
    standardiser: Standardiser,
    n_clusters: int,
    clients: Sequence[ClientRecord],
    rounds: Sequence[RoundRecord],
    n_params: int,
    models: Iterable[ModelRecord] = (),
    metrics: Mapping[str, Mapping[str, float]] | None = None,
    uses: Mapping[str, str] | None = None,
    similar_k: int = 3,
    provenance: Mapping[str, str] | None = None,
) -> None:
    """Write the whole federation graph in one transaction (idempotent: everything MERGEs)."""
    dim = len(SIGNATURE_FEATURES)
    db.execute(
        f"CREATE VECTOR INDEX {SIGNATURE_INDEX} IF NOT EXISTS FOR (c:{Label.CLIENT}) ON c.signature "
        f"OPTIONS {{indexConfig: {{`vector.dimensions`: {dim}, `vector.similarity_function`: 'cosine'}}}}"
    ).consume()
    extra = list(models)
    round_rows, model_rows = _round_rows(rounds, n_params)
    with transaction(db):
        merge_nodes(
            db,
            Label.FEDERATION,
            [
                {
                    "id": federation_id,
                    "signature_features": list(SIGNATURE_FEATURES),
                    "signature_mean": standardiser.mean.round(6).tolist(),
                    "signature_scale": standardiser.scale.round(6).tolist(),
                    "n_clusters": n_clusters,
                    **(provenance or {}),
                }
            ],
        )
        db.execute(
            f"UNWIND $rows AS r MERGE (c:{Label.CLIENT} {{id: r.id}}) "
            "SET c.site = r.site, c.climate = r.climate, c.role = r.role, c.n_meters = r.n_meters, "
            "c.n_samples = r.n_samples, c.cluster = r.cluster, c.signature_raw = r.raw, "
            f"c.signature = vector(r.signature, {dim}, FLOAT32)",
            {"rows": [_client_row(c) for c in clients]},
        ).consume()
        merge_relationships(
            db,
            Rel.MEMBER_OF,
            Label.CLIENT,
            Label.FEDERATION,
            ({"src": c.id, "dst": federation_id} for c in clients),
        )
        merge_nodes(db, Label.FED_ROUND, round_rows)
        merge_nodes(db, Label.MODEL_VERSION, model_rows)
        merge_nodes(db, Label.MODEL_VERSION, (_model_row(m, n_params) for m in extra))
        _link_rounds(db, rounds)
        merge_relationships(
            db,
            Rel.DERIVED_FROM,
            Label.MODEL_VERSION,
            Label.MODEL_VERSION,
            ({"src": m.id, "dst": m.derived_from} for m in extra if m.derived_from is not None),
        )
        if metrics:
            merge_nodes(db, Label.MODEL_VERSION, ({"id": k, **v} for k, v in metrics.items()))
        if uses:
            merge_relationships(
                db,
                Rel.USES_MODEL,
                Label.CLIENT,
                Label.MODEL_VERSION,
                ({"src": c, "dst": m} for c, m in uses.items()),
            )
        db.execute(
            f"MATCH (a:{Label.CLIENT}), (b:{Label.CLIENT}) WHERE a.id <> b.id "
            "WITH a, b, vector.similarity.cosine(a.signature, b.signature) AS score "
            "ORDER BY score DESC "
            "WITH a, collect({b: b, score: score})[0..$k] AS nearest "
            "UNWIND nearest AS n "
            "WITH a, n.b AS b, n.score AS score "
            f"MERGE (a)-[s:{Rel.SIMILAR_TO}]->(b) SET s.score = score",
            {"k": similar_k},
        ).consume()


def _client_row(c: ClientRecord) -> dict[str, Any]:
    return {
        "id": c.id,
        "site": c.site,
        "climate": c.climate,
        "role": c.role,
        "n_meters": c.n_meters,
        "n_samples": c.n_samples,
        "cluster": c.cluster,
        "raw": c.signature_raw.round(6).tolist(),
        "signature": c.signature.round(6).tolist(),
    }


def _model_row(m: ModelRecord, n_params: int) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": m.id,
        "kind": m.kind,
        "strategy": m.strategy,
        "weights_sha256": m.weights_sha256,
        "n_params": m.n_params or n_params,
        **m.metrics,
    }
    if m.owner is not None:
        row["owner"] = m.owner
    return row


def _participation(p: Participation) -> dict[str, Any]:
    """What the server knows of one client in one round: under secure aggregation, its sample count."""
    props: dict[str, Any] = {"n_samples": p.n_samples}
    if p.local_loss is not None:
        props["local_loss"] = round(p.local_loss, 6)
    if p.update_norm is not None:
        props["update_norm"] = round(p.update_norm, 6)
    return props


def _link_rounds(db: relate.Connection, rounds: Sequence[RoundRecord]) -> None:
    included: list[dict[str, Any]] = []
    trained: list[dict[str, Any]] = []
    derived: list[dict[str, Any]] = []
    for r in rounds:
        scope = round_scope(r.strategy, r.cluster, r.variant)
        round_id = f"{scope}/round-{r.round:03d}"
        trained.append({"src": model_id(scope, r.round), "dst": round_id})
        if r.round > 1:
            derived.append({"src": model_id(scope, r.round), "dst": model_id(scope, r.round - 1)})
        included += [{"src": round_id, "dst": p.client, "props": _participation(p)} for p in r.participants]
    merge_relationships(db, Rel.INCLUDED, Label.FED_ROUND, Label.CLIENT, included)
    merge_relationships(db, Rel.TRAINED_IN, Label.MODEL_VERSION, Label.FED_ROUND, trained)
    merge_relationships(db, Rel.DERIVED_FROM, Label.MODEL_VERSION, Label.MODEL_VERSION, derived)
