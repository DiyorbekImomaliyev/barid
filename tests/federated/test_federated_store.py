"""Signatures, clustering and the federation store with its catalogue queries."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from barid.catalog import Catalog
from barid.federated.dataset import ClientData
from barid.federated.federation import ClientRecord, ModelRecord, write_federation
from barid.federated.model import fingerprint, n_params
from barid.federated.signature import (
    SIGNATURE_FEATURES,
    Standardiser,
    cluster,
    cosine_score,
    signature_from_row,
)
from barid.federated.strategies import FedConfig, RoundRecord, fine_tune, run_federated
from barid.store import open_store

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return Catalog.load(REPO / "queries")


def test_signature_from_row() -> None:
    row = {
        "use_mix": [0.5, 0.5, 0, 0, 0, 0],
        "log_area_p25": 3.5,
        "log_area_p50": 3.8,
        "log_area_p75": 4.1,
        "cdd18": 2900.0,
        "meters": 100,
    }
    sig = signature_from_row(row)
    assert sig.shape == (len(SIGNATURE_FEATURES),)
    assert sig[-2] == pytest.approx(2.9)
    assert sig[-1] == pytest.approx(2.0)
    with pytest.raises(TypeError):
        signature_from_row({**row, "use_mix": "x"})


def test_standardiser_cosine_and_clusters() -> None:
    signatures = [np.array([1.0, 0.0, 5.0]), np.array([0.9, 0.1, 5.0]), np.array([0.0, 1.0, 5.0])]
    st = Standardiser.fit(signatures)
    z = np.vstack([st(s) for s in signatures])
    assert np.allclose(z[:, :2].mean(axis=0), 0)
    assert st.scale[2] == 1.0  # a constant feature is not blown up
    assert cosine_score(z[0], z[0]) == pytest.approx(1.0)
    assert cosine_score(z[0], -z[0]) == pytest.approx(0.0)
    assert cosine_score(np.zeros(3), z[0]) == 0.5
    labels = cluster({"x": z[0], "y": z[1], "z": z[2]}, 2)
    assert labels == {"x": 0, "y": 0, "z": 1}
    assert cluster({"x": z[0]}, 3) == {"x": 0}


def _federation(clients: list[ClientData], fed_config: FedConfig) -> tuple[Any, Standardiser, dict[str, Any]]:
    records: list[RoundRecord] = []
    model = run_federated(clients, fed_config, 0, strategy="fedavg", recorder=records.append)
    raw = {c.id: np.random.default_rng(i).normal(size=len(SIGNATURE_FEATURES)) for i, c in enumerate(clients)}
    st = Standardiser.fit(list(raw.values()))
    members = [
        ClientRecord(c.id, "S", "hot", "test", len(c.meters), c.n_samples, raw[c.id], st(raw[c.id]), 0)
        for c in clients
    ]
    final = f"fedavg/v{fed_config.rounds:03d}"
    personalised = [
        ModelRecord(
            id=f"fedavg/personalised/{c.id}",
            kind="personalised",
            strategy="fedavg",
            weights_sha256=fingerprint(fine_tune(model, c, fed_config, 0)),
            n_params=n_params(model),
            derived_from=final,
            owner=c.id,
            metrics={"cv_rmse": 10.0},
        )
        for c in clients
    ]
    db = open_store(":memory:")
    write_federation(
        db,
        federation_id="test-federation",
        standardiser=st,
        n_clusters=1,
        clients=members,
        rounds=records,
        n_params=n_params(model),
        models=personalised,
        metrics={final: {"cv_rmse": 12.5}},
        uses={c.id: f"fedavg/personalised/{c.id}" for c in clients},
        similar_k=2,
    )
    return db, st, raw


def test_federation_store_answers_provenance_questions(
    clients: list[ClientData], fed_config: FedConfig, catalog: Catalog
) -> None:
    db, st, raw = _federation(clients, fed_config)
    lineage = db.execute(
        catalog.get("fl_model_lineage").statement, {"model": "fedavg/personalised/a"}
    ).fetchall()
    assert [r["depth"] for r in lineage] == list(range(fed_config.rounds + 1))
    assert lineage[0]["kind"] == "personalised"
    assert lineage[-1]["round"] == 1
    assert {c["client"] for c in lineage[1]["clients"]} == {"a", "b", "c"}

    hit = db.execute(catalog.get("fl_contamination").statement, {"client": "b", "round": 3}).fetchall()
    globals_hit = sorted(r["round"] for r in hit if r["kind"] == "global")
    assert globals_hit == list(range(3, fed_config.rounds + 1))
    deployed = {u for r in hit for u in r["deployed_by"]}
    assert deployed == {"a", "b", "c"}

    similar = db.execute(
        catalog.get("fl_similar_clients").statement, {"signature": st(raw["a"]).tolist(), "k": 2}
    ).fetchall()
    assert similar[0]["client"] == "a"
    assert similar[0]["score"] == pytest.approx(1.0, abs=1e-5)

    edges = db.execute("MATCH (:Client)-[s:SIMILAR_TO]->(:Client) RETURN count(s) AS n").fetchall()
    assert edges[0]["n"] == 3 * 2
    fed = db.execute("MATCH (f:Federation)<-[:MEMBER_OF]-(c:Client) RETURN f, count(c) AS n").fetchall()
    assert fed[0]["n"] == 3
    metric = db.execute("MATCH (m:ModelVersion {id: $id}) RETURN m.cv_rmse AS cv", {"id": "fedavg/v006"})
    assert metric.fetchall()[0]["cv"] == 12.5
    db.close()


def test_write_federation_is_idempotent(clients: list[ClientData], fed_config: FedConfig) -> None:
    db, st, raw = _federation(clients, fed_config)
    counts = "MATCH (n) RETURN count(n) AS n"
    before = db.execute(counts).fetchall()[0]["n"]
    members = [
        ClientRecord(c.id, "S", "hot", "test", 3, c.n_samples, raw[c.id], st(raw[c.id]), 0) for c in clients
    ]
    write_federation(
        db,
        federation_id="test-federation",
        standardiser=st,
        n_clusters=1,
        clients=members,
        rounds=[],
        n_params=1,
    )
    assert db.execute(counts).fetchall()[0]["n"] == before
    db.close()
