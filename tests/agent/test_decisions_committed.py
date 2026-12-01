"""The committed decisions clone is the committed campus store's decision subgraph, byte for byte."""

from __future__ import annotations

from pathlib import Path

import pytest

from barid.agent.audit import DECISIONS, clone_decisions
from barid.agent.settings import CAMPUS_BUNDLE


def _files(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()
    }


def test_the_committed_clone_is_the_campus_stores_decisions(tmp_path: Path) -> None:
    if not CAMPUS_BUNDLE.exists():
        pytest.skip("campus store not built")
    fresh = clone_decisions(CAMPUS_BUNDLE, tmp_path)
    committed = DECISIONS / fresh.name
    assert committed.is_dir(), "run `barid audit decisions` and commit stores/decisions"
    assert _files(fresh) == _files(committed), "run `barid audit decisions` after a store rebuild"
