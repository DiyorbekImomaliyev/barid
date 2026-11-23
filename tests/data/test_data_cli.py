"""``barid data``: argument checks, exit codes and output."""

from __future__ import annotations

from pathlib import Path

import pytest
from _fakeweb import FakeWeb
from typer.testing import CliRunner

from barid.data import cli
from barid.data.registry import DataFile, Dataset

runner = CliRunner()


def _upper(directory: Path, spec: DataFile) -> None:
    (directory / spec.path).write_bytes((directory / spec.inputs[0]).read_bytes().upper())


@pytest.fixture
def only_synthetic(synthetic: Dataset, monkeypatch: pytest.MonkeyPatch) -> Dataset:
    monkeypatch.setattr(cli, "DATASETS", {synthetic.id: synthetic})
    monkeypatch.setattr(cli, "DERIVERS", {"upper": _upper})
    return synthetic


def test_list_shows_every_dataset(tmp_path: Path) -> None:
    result = runner.invoke(cli.app, ["list", "--data-dir", str(tmp_path)])
    assert result.exit_code == 0
    assert all(d in result.output for d in ("D001", "D004", "D007")) and "none" in result.output


@pytest.mark.parametrize("args", [["verify"], ["verify", "D001", "--all"], ["fetch", "D999"]])
def test_bad_selection_exits_2(args: list[str], tmp_path: Path) -> None:
    assert runner.invoke(cli.app, [*args, "--data-dir", str(tmp_path)]).exit_code == 2


def test_verify_reports_missing_files(tmp_path: Path) -> None:
    result = runner.invoke(cli.app, ["verify", "d007", "--data-dir", str(tmp_path)])
    assert result.exit_code == 1 and "3 missing" in result.output and "QUD.csv" in result.output


def test_fetch_then_verify(only_synthetic: Dataset, web: FakeWeb, tmp_path: Path) -> None:
    root = str(tmp_path)
    first = runner.invoke(cli.app, ["fetch", "--all", "--data-dir", root, "-v"])
    assert first.exit_code == 1  # the external file is still missing
    assert "4 fetched" in first.output and "run the other tool" in first.output
    (tmp_path / only_synthetic.directory_name / "extract.parquet").write_bytes(b"PAR")
    second = runner.invoke(cli.app, ["verify", "T001", "--data-dir", root, "--variant", "main"])
    assert second.exit_code == 0 and "5 ok" in second.output
    again = runner.invoke(cli.app, ["fetch", "T001", "--data-dir", root])
    assert again.exit_code == 0 and "5 ok" in again.output
