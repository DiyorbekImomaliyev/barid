"""The downloads on this machine match the committed manifests (skipped where data/raw is absent)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from barid.data.derive import DERIVERS
from barid.data.registry import DATASETS, fetch, present_variant, verify
from barid.stores.registry import repo_root

RAW = repo_root() / "data" / "raw"
PRESENT = [k for k in sorted(DATASETS) if present_variant(DATASETS[k], RAW) is not None]


@pytest.mark.data
@pytest.mark.skipif(not PRESENT, reason="no dataset downloaded under data/raw")
@pytest.mark.parametrize("dataset_id", PRESENT)
def test_local_copy_matches_its_pins(dataset_id: str) -> None:
    dataset = DATASETS[dataset_id]
    quick = dataset.total_bytes() > 100_000_000  # hash the small ones, size-check the rest
    assert {r.status for r in verify(dataset, RAW, quick=quick)} == {"ok"}


@pytest.mark.data
@pytest.mark.skipif("D005" not in PRESENT, reason="D005 not downloaded")
def test_weather_csvs_are_reproduced_byte_for_byte(tmp_path: Path) -> None:
    dataset = DATASETS["D005"]
    copy = tmp_path / dataset.directory_name
    copy.mkdir()
    for raw in (RAW / dataset.directory_name).glob("*.json"):
        shutil.copy(raw, copy / raw.name)
    results = list(fetch(dataset, tmp_path, DERIVERS))
    assert {r.status for r in results} == {"ok", "fetched"}
    assert all(r.detail == "" for r in results)
