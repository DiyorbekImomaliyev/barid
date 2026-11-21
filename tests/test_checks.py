"""CI invariants in queries/checks: silent on a well-formed building, loud on a broken one."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import relate
from typer.testing import CliRunner

from barid.catalog import Catalog
from barid.cli import app
from barid.store import clone, open_store

REPO = Path(__file__).resolve().parents[1]
CHECKS = Catalog.load(REPO / "queries").of_kind("checks")

WELL_FORMED = """
CREATE (ch:Chiller {id: 'CH-1'}), (ets:ETS {id: 'ETS-1'}),
       (ahu:AHU {id: 'AHU-1'}), (vav:VAV {id: 'VAV-1'}), (fcu:FCU {id: 'FCU-1'}),
       (z1:Zone {id: 'Z1'}), (z2:Zone {id: 'Z2'})
CREATE (ch)-[:CHW_SUPPLIES]->(ahu), (ahu)-[:FEEDS]->(vav), (vav)-[:SERVES]->(z1),
       (ets)-[:CHW_SUPPLIES]->(fcu), (fcu)-[:SERVES]->(z2)
"""


def _violations(db: relate.Connection) -> dict[str, int]:
    return {check.id: len(db.execute(check.statement).fetchall()) for check in CHECKS}


def test_checks_exist() -> None:
    assert CHECKS, "queries/checks must not be empty"


def test_well_formed_building_passes_every_check() -> None:
    db = open_store(":memory:")
    db.execute(WELL_FORMED).consume()
    assert _violations(db) == dict.fromkeys(_violations(db), 0)


def test_broken_building_is_reported() -> None:
    db = open_store(":memory:")
    db.execute(WELL_FORMED).consume()
    db.execute("CREATE (:VAV {id: 'VAV-orphan'}), (:Zone {id: 'Z-orphan'})").consume()
    found = _violations(db)
    assert found["check_vav_without_zone"] == 1
    assert found["check_zone_without_supply"] == 1


@pytest.mark.cli
@pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed")
def test_check_stores_command(tmp_path: Path) -> None:
    work = tmp_path / "work"
    db = open_store(work)
    db.execute(WELL_FORMED).consume()
    db.close()
    clone(work, tmp_path / "bundles" / "good.rl")
    result = CliRunner().invoke(app, ["check-stores", "--stores", str(tmp_path / "bundles")])
    assert result.exit_code == 0, result.output
    assert "pass" in result.output
