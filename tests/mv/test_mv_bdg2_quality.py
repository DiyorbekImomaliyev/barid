"""TOWT baseline quality on real BDG2 meters (skipped without data)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from barid.federated.bdg2 import BDG2_DIR, Bdg2
from barid.mv.bdg2_quality import assess_meters, markdown, summarise
from barid.mv.cli import app

pytestmark = [
    pytest.mark.data,
    pytest.mark.skipif(not (BDG2_DIR / "metadata" / "metadata.csv").exists(), reason="BDG2 not downloaded"),
]


@pytest.fixture(scope="module")
def bdg2() -> Bdg2:
    return Bdg2()


def test_baseline_quality_report(bdg2: Bdg2) -> None:
    meters = bdg2.usable_meters("Panther")[:4]
    results = assess_meters(bdg2, meters)
    summary = summarise(results, len(meters))
    assert summary["meters_fitted"] == len(results) > 0
    assert summary["overall"]["meters"] == len(results)
    text = markdown(summary)
    assert "Guideline 14" in text
    assert "| **All** |" in text


def test_cli_writes_strict_json_and_markdown(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["bdg2-quality", "--site", "Panther", "--out", str(tmp_path)])
    assert result.exit_code == 0, result.output
    summary = json.loads((tmp_path / "bdg2_baseline_quality.json").read_text())
    assert summary["meters_considered"] == 21
    assert (tmp_path / "bdg2_baseline_quality.md").read_text().startswith("# TOWT baseline quality")
