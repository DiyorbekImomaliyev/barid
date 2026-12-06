"""Content fingerprints: what they cover, what they ignore, and the committed FINGERPRINTS file.

The committed stores themselves are checked against FINGERPRINTS in ``test_read_only.py``,
which also proves that reading them changes no byte.
"""

from __future__ import annotations

import datetime as dt
import shutil
import subprocess
from pathlib import Path

import pytest
import relate
from typer.testing import CliRunner

from barid.agent.digest import canonical
from barid.agent.fingerprint import compare, encode, fingerprint, fingerprint_store, read_content
from barid.paths import BuildContext
from barid.schema import Label
from barid.store import merge_nodes, open_store
from barid.stores import registry
from barid.stores.cli import app
from barid.stores.fingerprint import Entry, committed_bundles, read_entries, render, update_entries
from barid.stores.reproduce import INPUTS, prepare, reproduce

REPO = Path(__file__).resolve().parents[2]
FINGERPRINTS = REPO / "stores" / "FINGERPRINTS"
needs_cli = pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed")

# Every value type a property can hold, written in one statement so no parameter converts it.
_EVERY_TYPE = """
CREATE (:Kind:Addressable {id: 'a', i: 1, f: 1.0, s: 'é', b: true, l: [1, 2], ls: ['x'],
        d: date('2025-12-31'), dt: datetime('2025-01-01T10:00:00+03:00'),
        z: datetime('2025-01-01T10:00:00[Asia/Qatar]'), ns: datetime('2025-01-01T10:00:00.123456789Z'),
        ldt: localdatetime('2025-01-01T10:00:00'), t: time('10:00:00+03:00'), lt: localtime('10:00:00'),
        du: duration('P1Y2M3DT4H5M6.5S'), p: point({x: 1.5, y: 2.0}),
        g: point({latitude: 25.3, longitude: 51.4}), v: vector([0.25, 0.5], 2, FLOAT32)})
       -[:LINKS {w: 2}]->(:Kind:Addressable {id: 'b'}),
       (:Loose {n: 1}), (:Loose {n: 1})
"""


def _graph(statements: list[str]) -> relate.Connection:
    db = relate.connect(":memory:")
    for statement in statements:
        db.execute(statement).consume()
    return db


def test_a_value_keeps_its_type() -> None:
    assert canonical(encode(1)) == "1" and canonical(encode(1.0)) == "1.0"
    assert encode(dt.date(2025, 1, 1)) == {"date": "2025-01-01"}
    assert encode(dt.datetime(2025, 1, 1, 10, tzinfo=dt.UTC)) == {"datetime": "2025-01-01T10:00:00+00:00"}
    assert encode(dt.datetime(2025, 1, 1, 10)) == {"localdatetime": "2025-01-01T10:00:00"}
    assert encode([1, "a", None]) == [1, "a", None]
    with pytest.raises(TypeError, match="no fingerprint encoding"):
        encode(object())


def test_every_property_type_reads_and_the_fingerprint_is_stable() -> None:
    db = _graph([_EVERY_TYPE])
    content = read_content(db)
    first = fingerprint(db)
    assert (first.nodes, first.relationships) == (4, 1)
    assert first == fingerprint(db)
    line = next(n.line for n in content.nodes if '"id":"a"' in n.line)
    for token in (
        '"z":{"datetime":"2025-01-01T10:00+03:00[Asia/Qatar]"}',
        '"v":{"vector":["FLOAT32",[0.25,0.5]]}',
    ):
        assert token in line
    assert '"f":1.0' in line and '"i":1,' in line


def test_creation_order_and_internal_ids_do_not_matter() -> None:
    nodes = [
        "CREATE (:A:Addressable {id: 'x', v: 1})",
        "CREATE (:B:Addressable {id: 'y', v: [1.5]})",
        "CREATE (:C)",
    ]
    link = "MATCH (a {id: 'x'}), (b {id: 'y'}) CREATE (a)-[:R]->(b)"
    forward = fingerprint(_graph([*nodes, link]))
    backward = fingerprint(_graph([*reversed(nodes), link]))
    assert forward.digest == backward.digest


def test_a_changed_value_is_named_by_group_and_by_node() -> None:
    before = _graph(["CREATE (:A:Addressable {id: 'x', v: 1})-[:R]->(:B:Addressable {id: 'y'})"])
    after = _graph(["CREATE (:A:Addressable {id: 'x', v: 2})-[:R]->(:B:Addressable {id: 'y'})"])
    old, new = read_content(before), read_content(after)
    assert old.fingerprint().digest != new.fingerprint().digest
    assert old.fingerprint().differences(new.fingerprint()) == ["label A:Addressable 1 -> 1"]
    assert compare(old, new) == ["node x: v 1 -> 2"]


def test_a_relationship_is_keyed_by_its_endpoints_ids() -> None:
    one = _graph(["CREATE (:A:Addressable {id: 'x'})-[:R]->(:A:Addressable {id: 'y'})"])
    other = _graph(["CREATE (:A:Addressable {id: 'y'})-[:R]->(:A:Addressable {id: 'x'})"])
    assert fingerprint(one).labels == fingerprint(other).labels
    assert fingerprint(one).types != fingerprint(other).types
    y_to_x = '{"end":{"id":"x"},"properties":{},"start":{"id":"y"},"type":"R"}'
    x_to_y = '{"end":{"id":"y"},"properties":{},"start":{"id":"x"},"type":"R"}'
    assert compare(read_content(one), read_content(other)) == [
        f"relationship {y_to_x} only in the rebuilt store",
        f"relationship {x_to_y} only in the committed store",
    ]


def test_nodes_without_a_unique_id_are_keyed_by_content() -> None:
    twins = fingerprint(_graph(["CREATE (:A {id: 'x'}), (:A {id: 'x'})-[:R]->(:B {n: 1})"]))
    assert (twins.nodes, twins.relationships) == (3, 1)
    one = fingerprint(_graph(["CREATE (:A {id: 'x'})-[:R]->(:B {n: 1})"]))
    assert one.digest != twins.digest


@pytest.mark.cli
@needs_cli
def test_the_same_graph_has_one_fingerprint_in_every_layout(tmp_path: Path) -> None:
    folder = tmp_path / "folder"
    db = relate.connect(str(folder))
    db.execute(_EVERY_TYPE).consume()
    db.close()
    for layout, extra in (("bundle.rl", []), ("json", ["--to-snapshot-format", "json"])):
        subprocess.run(["relate", "clone", *extra, str(folder), str(tmp_path / layout)], check=True)
    digests = {fingerprint_store(tmp_path / name).digest for name in ("folder", "bundle.rl", "json")}
    assert len(digests) == 1


# --- The FINGERPRINTS file --------------------------------------------------------------------------


def test_the_file_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "FINGERPRINTS"
    a = Entry("a.rl", "sha256:" + "1" * 64, 10, 20, "1.4.0", "2.0.0")
    b = Entry("b.rl", "sha256:" + "2" * 64, 1, 0, "-", "-")
    path.write_text(render([b, a]), encoding="utf-8")
    assert read_entries(path) == {"a.rl": a, "b.rl": b}
    assert path.read_text(encoding="utf-8").index("a.rl") < path.read_text(encoding="utf-8").index("b.rl")
    newer = Entry("b.rl", "sha256:" + "3" * 64, 2, 1, "1.4.0", "2.0.0")
    update_entries({"b.rl": newer}, path)
    assert read_entries(path) == {"a.rl": a, "b.rl": newer}


def test_a_malformed_line_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "FINGERPRINTS"
    path.write_text("a.rl sha256:1 ten 2 1.4.0 2.0.0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="line 1"):
        read_entries(path)


def test_every_committed_store_has_one_line() -> None:
    if not FINGERPRINTS.is_file():
        pytest.skip("stores/FINGERPRINTS not generated")
    entries = read_entries(FINGERPRINTS)
    assert sorted(entries) == [p.name for p in committed_bundles(REPO)]
    assert FINGERPRINTS.read_text(encoding="utf-8") == render(entries.values())


def test_the_cli_prints_a_store_fingerprint(tmp_path: Path) -> None:
    store = tmp_path / "s"
    db = relate.connect(str(store))
    db.execute("CREATE (:A:Addressable {id: 'x'})").consume()
    db.close()
    expected = fingerprint_store(store).digest
    result = CliRunner().invoke(app, ["fingerprint", str(store)])
    assert result.exit_code == 0, result.output
    assert result.output.startswith(f"{expected}  1 nodes  0 relationships")
    as_json = CliRunner().invoke(app, ["fingerprint", "--json", str(store)])
    assert '"A:Addressable"' in as_json.output
    assert CliRunner().invoke(app, ["fingerprint", "--check", str(store)]).exit_code == 2


# --- Reproduce --------------------------------------------------------------------------------------


def tiny_builder(ctx: BuildContext) -> dict[str, int]:
    """A one-node store, which the registry loads by name for the reproduce test."""
    db = open_store(ctx.work_dir)
    merge_nodes(db, Label.SITE, [{"id": "TINY", "tz": "Asia/Qatar"}])
    db.close()
    return {"Site": 1}


def test_reproduce_builds_only_in_an_empty_scratch_folder(tmp_path: Path) -> None:
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "file").write_text("x")
    with pytest.raises(FileExistsError, match="not empty"):
        prepare(tmp_path / "busy", REPO)
    prepare(tmp_path / "fresh", REPO)
    for path in INPUTS:
        assert (tmp_path / "fresh" / path).exists()
    assert (tmp_path / "fresh" / "data" / "raw").is_dir()


@pytest.mark.cli
@needs_cli
def test_reproduce_compares_a_rebuild_with_the_committed_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = registry.StoreSpec(id="tiny", title="Tiny", builder=f"{__name__}:tiny_builder", licence="test")
    monkeypatch.setitem(registry.STORES, "tiny", spec)
    first = next(reproduce(["tiny"], tmp_path / "one", {}, root=REPO))
    assert not first.same and first.differences == ["tiny.rl has no line in FINGERPRINTS"]
    again = next(reproduce(["tiny"], tmp_path / "two", {"tiny.rl": first.rebuilt}, root=REPO))
    assert again.same and again.differences == []
    assert again.rebuilt.fingerprint == first.rebuilt.fingerprint
    assert not (REPO / "stores" / "tiny.rl").exists()
