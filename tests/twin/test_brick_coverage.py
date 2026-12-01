"""The Brick coverage report: per-source aggregates, and nothing per model for unlicensed sources."""

from __future__ import annotations

from pathlib import Path

import pytest
from _brick_model import MODEL

from barid.fdd import coverage as brick_coverage
from barid.fdd.coverage import SOURCES, Source, coverage, coverage_markdown
from barid.stores.registry import repo_root

REPO = repo_root()


def _source(key: str, *, per_model: bool) -> Source:
    return Source(key, key.title(), "test", per_model, lambda _raw: [(f"{key}-building", lambda: MODEL)])


def test_licensed_sources_list_each_model(tmp_path: Path) -> None:
    summary = coverage(tmp_path, REPO / "queries", [_source("shown", per_model=True)])["sources"]["shown"]
    assert summary["imported"] == 1 and summary["ahus"] == 1
    assert summary["ahu_roles_pct"]["supply_air_temp"] == 100.0
    assert summary["ahu_roles_pct"]["supply_fan_status"] == 100.0
    assert summary["per_model"][0]["model"] == "shown-building"
    assert summary["checks"]["check_meter_unattached"] == {"models_failing": 0, "rows": 0}


def test_aggregate_only_sources_publish_no_model_names(tmp_path: Path) -> None:
    payload = coverage(tmp_path, REPO / "queries", [_source("hidden", per_model=False)])
    assert "per_model" not in payload["sources"]["hidden"]
    text = coverage_markdown(payload)
    assert "hidden-building" not in text and "hidden-building" not in str(payload)
    assert "| models imported under the graph type | 1/1 |" in text


def test_a_refused_model_is_counted_not_raised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object) -> None:
        msg = "constraint violated"
        raise ValueError(msg)

    monkeypatch.setattr(brick_coverage, "build_graph", refuse)
    summary = coverage(tmp_path, REPO / "queries", [_source("shown", per_model=True)])["sources"]["shown"]
    assert summary["imported"] == 0 and summary["models"] == 1


@pytest.mark.data
@pytest.mark.skipif(
    not (REPO / "data" / "raw" / "D002_mortar" / "graphs").is_dir(), reason="Mortar (D002) not downloaded"
)
def test_every_downloaded_model_imports() -> None:
    payload = coverage(REPO / "data" / "raw", REPO / "queries", SOURCES)
    for summary in payload["sources"].values():
        assert summary["imported"] == summary["models"]
        assert summary["known_class_pct"] > 95
    assert payload["sources"]["mortar"]["models"] == 45
