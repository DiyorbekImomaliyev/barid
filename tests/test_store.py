"""Store helpers: batched merges, transactions and round-tripping through a folder store."""

from __future__ import annotations

from pathlib import Path

import pytest
import relate

from barid.schema import Label, Rel
from barid.store import merge_nodes, merge_relationships, open_store, transaction


def test_merge_nodes_is_idempotent_and_batched() -> None:
    db = open_store(":memory:")
    rows = [{"id": f"R{i}", "area_m2": float(i)} for i in range(25)]
    assert merge_nodes(db, Label.ROOM, rows, batch_size=7) == 25
    merge_nodes(db, Label.ROOM, rows, batch_size=7)
    assert db.execute("MATCH (r:Room) RETURN count(r) AS n").single()["n"] == 25


def test_merge_nodes_extra_labels() -> None:
    db = open_store(":memory:")
    merge_nodes(db, Label.POINT, [{"id": "P1", "kind": "temp"}], extra_labels=["Sensor"])
    assert db.execute("MATCH (p:Point:Sensor) RETURN count(p) AS n").single()["n"] == 1


def test_merge_relationships_sets_properties() -> None:
    db = open_store(":memory:")
    merge_nodes(db, Label.AHU, [{"id": "A"}])
    merge_nodes(db, Label.VAV, [{"id": "V1"}, {"id": "V2"}])
    merge_relationships(
        db,
        Rel.FEEDS,
        Label.AHU,
        Label.VAV,
        [{"src": "A", "dst": "V1", "props": {"design_cfm": 400.0}}, {"src": "A", "dst": "V2"}],
    )
    row = db.execute("MATCH (:AHU)-[f:FEEDS]->(v:VAV {id: 'V1'}) RETURN f.design_cfm AS cfm").single()
    assert row["cfm"] == 400.0
    assert db.execute("MATCH (:AHU)-[f:FEEDS]->() RETURN count(f) AS n").single()["n"] == 2


def test_transaction_rolls_back_on_error() -> None:
    db = open_store(":memory:")
    with pytest.raises(RuntimeError), transaction(db):
        merge_nodes(db, Label.SITE, [{"id": "S1"}])
        raise RuntimeError("boom")
    assert db.execute("MATCH (s:Site) RETURN count(s) AS n").single()["n"] == 0
    assert db.autocommit is True


def test_folder_store_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "b1"
    db = open_store(path)
    merge_nodes(db, Label.BUILDING, [{"id": "B1", "name": "Library"}])
    db.close()
    ro = open_store(path, read_only=True)
    assert ro.execute("MATCH (b:Building) RETURN b.name AS name").single()["name"] == "Library"
    with pytest.raises(relate.Error):
        ro.execute("CREATE (:Building {id: 'B2'})").consume()
