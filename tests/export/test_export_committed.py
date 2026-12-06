"""The committed campus store exports as a browser bundle, and the committed bundle is that export.

A store can pass every graph check and still not export (the wire format gives one property
name one type across the graph), and a bundle can go stale when a store or the catalogue
changes. Either way the browser would read something other than the store, so both are tests.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from barid.export.bundle import ExportOptions, export_store

REPO = Path(__file__).resolve().parents[2]
STORE = REPO / "stores" / "qa-doh-campus.rl"
BUNDLE = REPO / "web" / "public" / "data" / "qa-doh-campus"
MV_SERIES = REPO / "reports" / "mv" / "campus_I1_daily.csv"


@pytest.fixture(scope="module")
def exported(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if not STORE.exists():
        pytest.skip("campus store not built")
    out = tmp_path_factory.mktemp("bundle") / BUNDLE.name
    if shutil.which("relate") is None:
        pytest.skip("relate CLI not installed: the bundle's audit pack is made with `relate clone`")
    export_store(STORE, out, ExportOptions(queries=REPO / "queries", mv_series=MV_SERIES, audit_pack=True))
    return out


def test_the_committed_store_exports(exported: Path) -> None:
    assert sorted(p.name for p in exported.iterdir()) == sorted(p.name for p in BUNDLE.iterdir())


@pytest.mark.parametrize("name", sorted(p.name for p in BUNDLE.iterdir()))
def test_the_committed_bundle_is_the_export(exported: Path, name: str) -> None:
    assert (exported / name).read_bytes() == (BUNDLE / name).read_bytes(), (
        f"{name} is stale: run `make web-data` after a store or catalogue change"
    )
