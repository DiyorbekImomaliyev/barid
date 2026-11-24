"""Client stores and features built from the downloaded BDG2 subset (skipped without data)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from barid.catalog import Catalog
from barid.federated.bdg2 import BDG2_DIR, CLIENTS, Bdg2, client
from barid.federated.dataset import HOUR_FEATURES, METER_FEATURES, build_client_data
from barid.federated.signature import SIGNATURE_FEATURES, read_signature
from barid.federated.stores import build_client_store
from barid.store import open_store

REPO = Path(__file__).resolve().parents[2]

pytestmark = [
    pytest.mark.data,
    pytest.mark.skipif(not (BDG2_DIR / "metadata" / "metadata.csv").exists(), reason="BDG2 not downloaded"),
]


@pytest.fixture(scope="module")
def bdg2() -> Bdg2:
    return Bdg2()


def test_client_meter_counts_match_the_data_card(bdg2: Bdg2) -> None:
    counts = {spec.id: len(bdg2.client_meters(spec)) for spec in CLIENTS}
    assert counts == {
        "fox_edu": 51,
        "fox_other": 46,
        "bull_edu": 55,
        "bull_other": 40,
        "panther": 21,
        "cockatoo": 63,
        "eagle": 85,
    }


def test_client_data_has_no_load_features(bdg2: Bdg2) -> None:
    data = build_client_data(bdg2, client("panther"))
    assert data.train.hours.shape[1] == len(HOUR_FEATURES)
    assert data.meter_x.shape == (21, len(METER_FEATURES))
    assert data.train.index.year.unique().tolist() == [2016]
    assert data.test.index.year.unique().tolist() == [2017]
    assert np.nanmean(data.train.y) == pytest.approx(1.0, abs=0.01)  # normalised by the 2016 mean


def test_client_store_and_signature(bdg2: Bdg2, tmp_path: Path) -> None:
    summary = build_client_store(bdg2, client("panther"), tmp_path / "bdg2-panther")
    assert summary.meters == 21
    db = open_store(tmp_path / "bdg2-panther", read_only=True)
    rows = db.execute(
        "MATCH (m:Meter)-[:HAS_DAY]->(d:DayProfile) RETURN count(DISTINCT m) AS meters, count(d) AS days"
    ).fetchall()
    site = db.execute("MATCH (s:Site) RETURN s.licence AS licence, s.source AS source").fetchall()
    db.close()
    # Built from the Zenodo v1.0 release, not the CC BY-SA GitHub copy.
    assert site[0]["licence"] == "CC BY 4.0"
    assert "zenodo.3887306" in site[0]["source"]
    assert rows[0]["meters"] == 21
    assert rows[0]["days"] == summary.day_profiles
    signature = read_signature(tmp_path / "bdg2-panther")
    assert signature.shape == (len(SIGNATURE_FEATURES),)
    assert signature[: len(SIGNATURE_FEATURES) - 5].sum() == pytest.approx(1.0)


def test_registry_builds_a_client_bundle(tmp_path: Path) -> None:
    from barid.stores.registry import build  # noqa: PLC0415 - registry imports are lazy by design

    result = build("bdg2-panther", root=tmp_path, data_dir=BDG2_DIR.parent)
    assert result.bundle == tmp_path / "stores" / "bdg2-panther.rl"
    assert result.counts["Meter"] == 21
    assert result.bytes < 2_000_000
    db = open_store(result.bundle, read_only=True)
    try:
        for query in Catalog.load(REPO / "queries"):
            if query.id.startswith("check_"):
                assert db.execute(query.statement).fetchall() == [], query.id
    finally:
        db.close()
