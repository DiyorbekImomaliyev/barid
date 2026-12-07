"""``first-view.json``: the answers a listed site's bundle carries for its screens' first runs."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from barid.agent.digest import rows_digest
from barid.export import ExportOptions, export_connection
from barid.export.first_view import FILENAME, FORMAT, LIST, load_steps
from barid.export.sample import SAMPLE_ID, Sample
from barid.store import open_store

QUERIES = Path(__file__).resolve().parents[2] / "queries"

pytestmark = pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed")


def _queries(tmp_path: Path, runs: list[dict[str, object]]) -> Path:
    """A query root with the repository's catalogue and a first-view list for the sample."""
    root = tmp_path / "queries"
    shutil.copytree(QUERIES, root)
    (root / LIST).write_text(json.dumps({"format": 1, "sites": {SAMPLE_ID: runs}}), "utf-8")
    return root


def _export(sample: Sample, out: Path, queries: Path) -> dict[str, object]:
    db = open_store(sample.path, read_only=True)
    try:
        options = ExportOptions(queries=queries)
        return export_connection(db, out, dataset_id=SAMPLE_ID, source_name="sample", options=options)
    finally:
        db.close()


RUNS: list[dict[str, object]] = [
    {"query": "web_explore_rules", "params": {}},
    {"query": "agent_campus_overview", "params": {"limit": 100}},
]


def test_a_listed_site_carries_sorted_answers(sample: Sample, out: Path, tmp_path: Path) -> None:
    manifest = _export(sample, out, _queries(tmp_path, RUNS))
    assert manifest["files"]["first_view"] == FILENAME  # type: ignore[index]
    view = json.loads((out / FILENAME).read_text("utf-8"))
    assert (view["format"], view["bundle"]) == (FORMAT, manifest["digest"])
    assert [a["query"] for a in view["answers"]] == ["agent_campus_overview", "web_explore_rules"]
    for answer in view["answers"]:
        assert answer["rows"], answer["query"]
        assert answer["digest"] == rows_digest(answer["columns"], answer["rows"])


def test_the_file_is_the_same_byte_for_byte_on_another_export(sample: Sample, tmp_path: Path) -> None:
    queries = _queries(tmp_path, RUNS)
    first, second = tmp_path / "a" / SAMPLE_ID, tmp_path / "b" / SAMPLE_ID
    _export(sample, first, queries)
    _export(sample, second, queries)
    assert (first / FILENAME).read_bytes() == (second / FILENAME).read_bytes()


def test_a_site_with_no_runs_listed_carries_none(sample: Sample, out: Path, tmp_path: Path) -> None:
    manifest = _export(sample, out, _queries(tmp_path, []))
    assert "first_view" not in manifest["files"]  # type: ignore[operator]
    assert not (out / FILENAME).exists()


def test_the_load_finds_later_ends_by_their_key() -> None:
    types = {"vectors": {}, "points": [], "floats": [], "mixed_temporals": []} | {
        g: [] for g in ("dates", "datetimes", "local_datetimes", "times", "local_times", "durations")
    }
    steps = list(load_steps([], [{"s": "S-a", "t": "a", "type": "DESCRIBES"}], types, ends="Addressable"))
    assert "(b:Addressable {id: row.t})" in steps[1][0]
    assert steps[1][1] == {"rows": [{"s": "S-a", "t": "a", "type": "DESCRIBES", "props": {}, "tp": {}}]}
