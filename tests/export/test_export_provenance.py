"""A bundle's licence comes from the store's Bundle node; its attribution lines from the manifests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import relate

from barid.data.registry import DATASETS
from barid.export.bundle import ExportOptions, export_connection
from barid.export.provenance import attribution_lines, read_bundle, required_attributions
from barid.export.sample import Sample
from barid.export.wire import ExportError
from barid.schema import Label
from barid.store import merge_nodes, open_store

_ERA5 = ["Weather data by Open-Meteo.com", "Contains modified Copernicus Climate Change Service information"]


def _with_bundle(**props: Any) -> relate.Connection:
    db = open_store(":memory:")
    merge_nodes(db, Label.SITE, [{"id": "S", "name": "Campus", "licence": "Site licence"}])
    sources = ["campus.yaml", "D005"]
    bundle = {"title": "A campus", "licence": "CC BY 4.0", "sources": sources, "schema_version": "1"}
    merge_nodes(db, Label.BUNDLE, [{"id": "campus", **bundle, **props}])
    return db


def _export(db: relate.Connection, tmp_path: Path, **options: Any) -> dict[str, Any]:
    opts = ExportOptions(update_index=False, **options)
    manifest = export_connection(db, tmp_path / "o", dataset_id="o", source_name="mem", options=opts)
    return manifest["provenance"]


def test_the_weather_manifest_requires_two_attribution_lines() -> None:
    assert required_attributions(DATASETS["D005"]) == _ERA5


@pytest.mark.parametrize("dataset", ["D001", "D003", "D004"])
def test_attribution_by_citation_quotes_no_line(dataset: str) -> None:
    assert required_attributions(DATASETS[dataset]) == []


def test_lists_of_quoted_attributions_are_read_in_order() -> None:
    terms = "CC BY 4.0: commit with the attributions 'One', 'Two' and 'Three'. Quote 'nothing' else."
    dataset = DATASETS["D003"].model_copy(update={"redistribution": terms})
    assert required_attributions(dataset) == ["One", "Two", "Three"]


def test_each_line_is_given_once() -> None:
    assert attribution_lines(("D005", "x.yaml", "D001", "D005")) == _ERA5


def test_licence_sources_and_attributions_come_from_the_bundle_node(tmp_path: Path) -> None:
    provenance = _export(_with_bundle(), tmp_path)
    assert (provenance["licence"], provenance["licence_from"]) == ("CC BY 4.0", "bundle")
    assert provenance["attributions"] == _ERA5
    file, weather = provenance["sources"]
    assert file == {"id": "campus.yaml", "kind": "file"}
    assert (weather["id"], weather["kind"], weather["attributions"]) == ("D005", "dataset", _ERA5)
    assert weather["citation"] == DATASETS["D005"].citation
    assert weather["licence"] == DATASETS["D005"].variant().licence


def test_an_export_option_may_not_contradict_the_bundle_licence(tmp_path: Path) -> None:
    with pytest.raises(ExportError, match="contradicts"):
        _export(_with_bundle(), tmp_path, licence="Apache-2.0")
    assert _export(_with_bundle(), tmp_path, licence="CC BY 4.0")["licence_from"] == "bundle"


def test_without_a_bundle_node_the_site_licence_is_used(tmp_path: Path) -> None:
    db = open_store(":memory:")
    merge_nodes(db, Label.SITE, [{"id": "S", "name": "Campus", "licence": "Site licence"}])
    provenance = _export(db, tmp_path)
    assert (provenance["licence"], provenance["licence_from"]) == ("Site licence", "site")
    assert (provenance["sources"], provenance["attributions"]) == ([], [])
    assert _export(db, tmp_path, licence="Given")["licence_from"] == "export option"


def test_an_unknown_dataset_or_two_bundle_nodes_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ExportError, match="D999"):
        _export(_with_bundle(sources=["D999"]), tmp_path)
    db = _with_bundle()
    other = {"id": "other", "title": "B", "licence": "X", "sources": [], "schema_version": "1"}
    merge_nodes(db, Label.BUNDLE, [other])
    with pytest.raises(ExportError, match="2 Bundle nodes"):
        read_bundle(db)


def test_the_sample_states_its_licence_on_a_bundle_node(sample: Sample, tmp_path: Path) -> None:
    db = open_store(sample.path, read_only=True)
    try:
        provenance = _export(db, tmp_path)
    finally:
        db.close()
    assert (provenance["licence"], provenance["licence_from"]) == ("Apache-2.0", "bundle")
    assert provenance["sources"] == [{"id": "src/barid/export/sample.py", "kind": "file"}]
    assert provenance["attributions"] == []
