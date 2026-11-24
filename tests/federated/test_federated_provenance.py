"""Committed BDG2 artefacts come only from the CC BY 4.0 Zenodo release (no data needed)."""

from __future__ import annotations

from pathlib import Path

import pytest

from barid.data.registry import DATASETS
from barid.federated.bdg2 import PROVENANCE, USED_FILES, ZENODO_VARIANT, require_zenodo


def test_provenance_is_the_zenodo_record() -> None:
    variant = DATASETS["D001"].variant(ZENODO_VARIANT)
    assert PROVENANCE.licence == variant.licence == "CC BY 4.0"
    assert "zenodo.3887306" in PROVENANCE.source


def test_used_files_are_pinned_in_the_zenodo_variant() -> None:
    pinned = {f.path for f in DATASETS["D001"].variant(ZENODO_VARIANT).files}
    assert set(USED_FILES) <= pinned


def test_other_bdg2_files_are_refused(tmp_path: Path) -> None:
    root = tmp_path / "D001_bdg2"
    (root / "weather").mkdir(parents=True)
    (root / "weather" / "weather.csv").write_text("timestamp,site_id\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match=r"not the CC BY 4\.0 zenodo-v1\.0 release") as err:
        require_zenodo(root)
    assert "weather/weather.csv (mismatch)" in str(err.value)
    assert "metadata/metadata.csv (missing)" in str(err.value)
