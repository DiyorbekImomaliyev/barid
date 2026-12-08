"""The store registry: builders are looked up lazily, built into a fresh folder and packaged."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from barid.schema.vocabulary import Label
from barid.store import merge_nodes, open_store
from barid.stores import registry
from barid.stores.cli import app
from barid.stores.registry import STORES, BuildContext, StoreSpec, build


def tiny_builder(ctx: BuildContext) -> dict[str, int]:
    """A builder for tests: one site, written where the registry says, named by its params."""
    db = open_store(ctx.work_dir)
    merge_nodes(db, Label.SITE, [{"id": f"{ctx.store_id}-site", "tz": ctx.params.get("tz", "Asia/Qatar")}])
    db.close()
    return {"Site": 1}


def tiny_hook(ctx: BuildContext) -> dict[str, int]:
    """A post-build hook for tests: reads what the builder wrote, so it must run after it."""
    db = open_store(ctx.work_dir)
    sites = db.execute("MATCH (s:Site) SET s.checked = true RETURN count(s) AS n").fetchall()[0]["n"]
    db.close()
    return {"checked": int(sites)}


@pytest.fixture
def tiny_store(monkeypatch: pytest.MonkeyPatch) -> str:
    spec = StoreSpec(
        id="tiny",
        title="Tiny test store",
        builder=f"{__name__}:tiny_builder",
        licence="test",
        post_build=(f"{__name__}:tiny_hook",),
        params={"tz": "Asia/Riyadh"},
    )
    monkeypatch.setitem(STORES, spec.id, spec)
    return spec.id


def test_campus_store_is_registered() -> None:
    spec = STORES["qa-doh-campus"]
    assert spec.builder == "barid.twin.build:build_campus_store"
    assert callable(spec.load_builder())
    assert [h.__name__ for h in spec.load_hooks()] == [
        "write_campus_interventions",
        "detect_campus_faults",
        "verify_campus_interventions",
        "detect_unexplained_energy",
        "write_campus_ledger",  # replays the recorded sessions on a copy with cards and previews
        "write_inbox_cards",  # a card reads every finding, outcome and judgment
        "write_campus_previews",  # the twin's preview of each open card
        "write_search_entries",  # last: an entry reads the cards, findings, rooms, units and rules
    ]
    assert spec.params == {}


def test_campus_snapshot_is_the_same_build_cut_at_2025() -> None:
    full, snapshot = STORES["qa-doh-campus"], STORES["qa-doh-campus-2025"]
    assert snapshot.params == {"horizon": "2025-12-31"}
    assert (snapshot.builder, snapshot.post_build, snapshot.sources, snapshot.licence) == (
        full.builder,
        full.post_build,
        full.sources,
        full.licence,
    )


def test_all_builds_the_campus_snapshot_before_the_store_whose_ledger_reads_it() -> None:
    assert STORES["qa-doh-campus"].after == ("qa-doh-campus-2025",)
    order = registry.build_order(STORES)
    assert sorted(order) == sorted(STORES)
    assert order.index("qa-doh-campus-2025") < order.index("qa-doh-campus")
    assert registry.build_order(["qa-doh-campus"]) == ["qa-doh-campus"]


def test_build_order_rejects_a_cycle(monkeypatch: pytest.MonkeyPatch) -> None:
    for sid, other in (("a", "b"), ("b", "a")):
        monkeypatch.setitem(
            STORES, sid, StoreSpec(id=sid, title=sid, builder="x:y", licence="t", after=(other,))
        )
    with pytest.raises(ValueError, match="cycle"):
        registry.build_order(["a", "b"])


def test_build_all_follows_the_build_order(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[str] = []

    def fake_build(sid: str) -> registry.BuildResult:
        built.append(sid)
        return registry.BuildResult(store_id=sid, bundle=Path(f"{sid}.rl"), bytes=1, counts={})

    monkeypatch.setattr("barid.stores.cli.build", fake_build)
    result = CliRunner().invoke(app, ["build", "--all"])
    assert result.exit_code == 0, result.output
    assert built == registry.build_order(STORES)


def test_unknown_store_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(KeyError, match="unknown store"):
        build("nowhere", root=tmp_path)


def test_context_paths(tmp_path: Path) -> None:
    ctx = BuildContext(store_id="x", root=tmp_path, work_dir=tmp_path / "w", data_dir=tmp_path / "d")
    assert ctx.timeseries_dir == tmp_path / "stores" / "timeseries" / "x"
    assert ctx.reports_dir == tmp_path / "reports"
    assert ctx.params == {}


def test_build_command_needs_exactly_one_target() -> None:
    runner = CliRunner()
    assert runner.invoke(app, ["build"]).exit_code == 2
    assert runner.invoke(app, ["build", "qa-doh-campus", "--all"]).exit_code == 2
    assert runner.invoke(app, ["build", "nowhere"]).exit_code == 2


def test_list_shows_every_store() -> None:
    result = CliRunner().invoke(app, ["list"])
    assert result.exit_code == 0, result.output
    assert "qa-doh-campus" in result.output


@pytest.mark.cli
@pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed")
def test_build_packages_a_bundle(tiny_store: str, tmp_path: Path) -> None:
    stale = tmp_path / "stores" / "work" / tiny_store / "stale.txt"
    stale.parent.mkdir(parents=True)
    stale.write_text("left over from an earlier build")
    result = build(tiny_store, root=tmp_path)
    assert result.bundle == registry.bundle_path(tmp_path, tiny_store)
    assert result.bytes > 0 and result.counts == {"Site": 1, "checked": 1}
    assert not stale.exists()
    db = open_store(result.bundle, read_only=True)
    rows = db.execute("MATCH (s:Site) RETURN s.id AS id, s.checked AS checked, s.tz AS tz").fetchall()
    assert rows == [{"id": "tiny-site", "checked": True, "tz": "Asia/Riyadh"}]  # params reached the builder
    stamp = db.execute(
        "MATCH (b:Bundle) RETURN b.id AS id, b.licence AS licence, b.sources AS sources"
    ).fetchall()
    assert stamp == [{"id": "tiny", "licence": "test", "sources": []}]  # the bundle states its own licence
    db.close()
