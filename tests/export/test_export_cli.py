"""``barid export`` from the command line."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from barid.cli import app
from barid.export.sample import Sample

runner = CliRunner()


def test_export_sample(out: Path) -> None:
    result = runner.invoke(app, ["export", "--sample", "--out", str(out), "--profile-days", "5"])
    assert result.exit_code == 0, result.output
    manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    assert manifest["sample"] is True
    assert manifest["subset"]["day_profiles"]["days_per_meter"] == 5
    assert json.loads((out.parent / "index.json").read_text("utf-8"))["datasets"][0]["id"] == "sample"


def test_export_store_with_options_after_the_argument(sample: Sample, tmp_path: Path) -> None:
    out = tmp_path / "data" / "campus"
    args = ["export", str(sample.path), "--out", str(out), "--title", "Campus", "--measured"]
    result = runner.invoke(app, [*args, "--source", "Survey 2026", "--licence", "Apache-2.0"])
    assert result.exit_code == 0, result.output
    manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    assert (manifest["id"], manifest["title"], manifest["simulated"]) == ("campus", "Campus", False)
    provenance = manifest["provenance"]
    assert (provenance["source"], provenance["licence"]) == ("Survey 2026", "Apache-2.0")


def test_a_licence_the_bundle_node_contradicts_is_refused(sample: Sample, tmp_path: Path) -> None:
    out = tmp_path / "data" / "campus"
    result = runner.invoke(app, ["export", str(sample.path), "--out", str(out), "--licence", "CC-BY-4.0"])
    assert result.exit_code == 1
    assert "contradicts" in result.output


def test_over_budget_core_is_reported(sample: Sample, tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["export", str(sample.path), "--out", str(tmp_path / "x"), "--max-nodes", "5"]
    )
    assert result.exit_code == 0, result.output
    assert "over the" in result.output


def test_export_needs_a_store(tmp_path: Path) -> None:
    result = runner.invoke(app, ["export", "--out", str(tmp_path / "x")])
    assert result.exit_code != 0
    assert "--sample" in result.output


def test_export_reports_failures(tmp_path: Path) -> None:
    result = runner.invoke(app, ["export", str(tmp_path / "missing.rl"), "--out", str(tmp_path / "x")])
    assert result.exit_code == 1
    assert "no such store" in result.output
