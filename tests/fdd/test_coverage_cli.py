"""``barid fdd brick-coverage``: which Brick models the fault rules can run on, as a report."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from barid.fdd import cli


def test_brick_coverage_needs_the_downloads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "repo_root", lambda: tmp_path)
    (tmp_path / "queries").mkdir()
    result = CliRunner().invoke(cli.app, ["brick-coverage"])
    assert result.exit_code == 1
    assert "barid data fetch" in result.output


def test_brick_coverage_writes_the_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {"sources": {"bts": {"models": 3}, "lbnl": {"models": 1}}}
    read: list[tuple[Path, Path]] = []

    def fake_coverage(raw: Path, queries: Path) -> dict[str, Any]:
        read.append((raw, queries))
        return payload

    def fake_markdown(_payload: dict[str, Any]) -> str:
        return "# Brick coverage\n"

    monkeypatch.setattr(cli, "repo_root", lambda: tmp_path)
    monkeypatch.setattr(cli, "coverage", fake_coverage)
    monkeypatch.setattr(cli, "coverage_markdown", fake_markdown)
    result = CliRunner().invoke(cli.app, ["brick-coverage"])
    assert result.exit_code == 0, result.output
    assert read == [(tmp_path / "data" / "raw", tmp_path / "queries")]
    report = tmp_path / "reports" / "twin" / "brick_coverage.json"
    assert json.loads(report.read_text()) == payload
    assert report.with_suffix(".md").read_text() == "# Brick coverage\n"
    assert "(4 models)" in " ".join(result.output.split())
