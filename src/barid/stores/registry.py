"""Which stores Barid builds, and how.

A store is built in three steps: a *builder* writes a working folder store under
``stores/work/<id>/`` (and may write time series and reports next to it), the store's
*post-build hooks* run on that folder in order (stages that read the finished graph and
write their results into it, such as fault detection), then ``relate clone`` compacts it
into the distributable ``stores/<id>.rl``.

To add a store, append a :class:`StoreSpec` to ``STORES``. The builder is named as
``"package.module:function"`` and imported only when that store is built, so a store whose
extras are not installed never breaks the others. A builder takes a :class:`BuildContext`,
writes into ``ctx.work_dir`` through the ``barid.store`` helpers and returns node counts.
Hooks are named the same way, take the same context and return counts too; the registry
knows nothing about what they do, so a stage plugs into a store without the stores
module importing it.
"""

from __future__ import annotations

import importlib
import shutil
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import relate

from barid import __version__
from barid.paths import BuildContext, bundle_path, repo_root
from barid.schema import SCHEMA_VERSION, Label, stamp_labels
from barid.store import clone, open_store

__all__ = [
    "STORES",
    "BuildContext",
    "BuildResult",
    "Builder",
    "StoreSpec",
    "build",
    "build_order",
    "bundle_path",
    "repo_root",
]


Builder = Callable[[BuildContext], Mapping[str, int]]


@dataclass(frozen=True)
class StoreSpec:
    """One buildable store."""

    id: str
    title: str
    builder: str
    """``"package.module:function"``, a :data:`Builder`."""
    licence: str
    sources: tuple[str, ...] = field(default=())
    """Dataset ids (``D00x``) or files the store is built from."""
    post_build: tuple[str, ...] = field(default=())
    """``"package.module:function"`` hooks run in order on the working store before packaging."""
    params: Mapping[str, str] = field(default_factory=dict[str, str])
    """Free-form settings passed to the builder and hooks as :attr:`BuildContext.params`, so one
    builder can make several stores (the campus snapshot's ``horizon``)."""
    after: tuple[str, ...] = field(default=())
    """Stores a build of this one reads, so ``--all`` builds them first (see :func:`build_order`)."""
    schema: str = "barid.schema:apply_schema"
    """``"package.module:function"`` that applies the store's graph type and indexes to a connection:
    the shared Barid schema for every site store, the portfolio's own for the portfolio."""

    def load_builder(self) -> Builder:
        return cast("Builder", _load(self.builder))

    def load_hooks(self) -> list[Builder]:
        return [cast("Builder", _load(name)) for name in self.post_build]

    def load_schema(self) -> Callable[[relate.Connection], int]:
        return cast("Callable[[relate.Connection], int]", _load(self.schema))


def _load(name: str) -> Any:
    module_name, _, attr = name.partition(":")
    return getattr(importlib.import_module(module_name), attr)


_CAMPUS_HOOKS = (
    "barid.twin.build:write_campus_interventions",
    "barid.fdd.hooks:detect_campus_faults",
    "barid.mv.hooks:verify_campus_interventions",
    "barid.mv.hooks:detect_unexplained_energy",
    "barid.live.whatif:write_campus_agent_ledger",
    "barid.agent.build:write_inbox_cards",
    "barid.live.whatif:write_campus_previews",
    "barid.agent.build:write_search_entries",
)
_CAMPUS_LICENCE = "CC BY 4.0 (Barid-authored; weather from ERA5 via Open-Meteo, CC BY 4.0)"
_CAMPUS_SOURCES = ("src/barid/twin/scenarios/doha_campus.yaml", "D005")

STORES: dict[str, StoreSpec] = {
    spec.id: spec
    for spec in (
        StoreSpec(
            id="qa-doh-campus",
            title=(
                "QA-DOH Campus: fictional Doha campus twin with simulated cooling data, "
                "2024-01-01 to 2026-10-31, interventions I1 and I2"
            ),
            builder="barid.twin.build:build_campus_store",
            licence=_CAMPUS_LICENCE,
            sources=_CAMPUS_SOURCES,
            post_build=_CAMPUS_HOOKS,
            # The agent ledger hook replays the recorded sessions, which were recorded against
            # the snapshot, so the snapshot must be built first.
            after=("qa-doh-campus-2025",),
        ),
        StoreSpec(
            id="qa-doh-campus-2025",
            title=(
                "QA-DOH Campus as of 2025-12-31: the same twin cut at the end of 2025, intervention I1 only"
            ),
            builder="barid.twin.build:build_campus_store",
            licence=_CAMPUS_LICENCE,
            sources=_CAMPUS_SOURCES,
            post_build=_CAMPUS_HOOKS,
            params={"horizon": "2025-12-31"},
        ),
        StoreSpec(
            id="qa-doh-hotel",
            title=(
                "QA-DOH Hotel: fictional 300-key Doha hotel on district cooling with simulated cooling "
                "data, 2024-01-01 to 2026-10-31, planted faults H1 to H8, work order I3"
            ),
            builder="barid.twin.hotel.build:build_hotel_store",
            licence=_CAMPUS_LICENCE,
            sources=("src/barid/twin/scenarios/doha_hotel.yaml", "D005"),
            post_build=(
                "barid.fdd.hooks:detect_hotel_faults",
                "barid.mv.hooks:verify_hotel_interventions",
                "barid.live.whatif:write_hotel_agent_ledger",
                "barid.agent.build:write_hotel_inbox_cards",
                "barid.live.whatif:write_hotel_previews",
                "barid.agent.build:write_search_entries",
            ),
            # The hotel copies the campus's weather drivers (same ERA5 cell, same period).
            after=("qa-doh-campus",),
        ),
        *(
            StoreSpec(
                id=f"bdg2-{client}",
                title=f"BDG2 federation client {client}: buildings, chilled-water meters, typical days",
                builder=f"barid.federated.build:build_bdg2_{client}",
                licence="CC BY 4.0 (BDG2 v1.0, Zenodo 10.5281/zenodo.3887306; Miller et al. 2020)",
                sources=("D001",),
            )
            for client in (
                "fox_edu",
                "fox_other",
                "bull_edu",
                "bull_other",
                "panther",
                "cockatoo",
                "eagle",
            )
        ),
        StoreSpec(
            id="federation",
            title="BDG2 federation: clients, rounds, model versions and lineage (no data, no weights)",
            builder="barid.federated.build:build_federation",
            licence="CC BY 4.0 (derived from Building Data Genome 2 v1.0, Zenodo 10.5281/zenodo.3887306)",
            sources=("D001",),
        ),
        StoreSpec(
            id="qa-doh-portfolio",
            title=(
                "QA-DOH Portfolio: the campus and the hotel added up per building, with simulated data: "
                "plants, rules and their findings, measured outcomes, electricity by month, the calendar"
            ),
            builder="barid.stores.portfolio:build_portfolio_store",
            licence=_CAMPUS_LICENCE,
            sources=(
                "stores/qa-doh-campus.rl",
                "stores/qa-doh-hotel.rl",
                "stores/timeseries/qa-doh-campus/meters.parquet",
                "stores/timeseries/qa-doh-hotel/meters.parquet",
            ),
            # It adds up the committed site bundles, so they are built first.
            after=("qa-doh-campus", "qa-doh-hotel"),
            schema="barid.schema.portfolio:apply_portfolio_schema",
        ),
        StoreSpec(
            id="lbnl-ahu",
            title="LBNL single-duct AHU (simulated): Brick topology, points and the scored fault cases",
            builder="barid.fdd.lbnl_store:build_from_context",
            licence="CC BY 4.0 (LBNL FDD Data Sets, DOI 10.25984/1881324)",
            sources=("D004",),
        ),
    )
}
"""Every store Barid knows how to build, by id. Append new stores here."""


@dataclass(frozen=True)
class BuildResult:
    store_id: str
    bundle: Path
    bytes: int
    counts: Mapping[str, int]


def build_order(store_ids: Iterable[str]) -> list[str]:
    """``store_ids`` with every store after the stores it names in ``after`` (by id otherwise).

    Only the given stores are ordered; a dependency outside them is assumed to be built.
    """
    wanted = sorted(set(store_ids))
    done: list[str] = []
    visiting: set[str] = set()

    def visit(store_id: str) -> None:
        if store_id in done:
            return
        if store_id in visiting:
            msg = f"stores depend on each other in a cycle through {store_id!r}"
            raise ValueError(msg)
        visiting.add(store_id)
        for dependency in sorted(STORES[store_id].after):
            if dependency in wanted:
                visit(dependency)
        visiting.discard(store_id)
        done.append(store_id)

    for store_id in wanted:
        visit(store_id)
    return done


_STAMP = f"MERGE (b:{Label.BUNDLE} {{id: $id}}) SET b += $props"
_LEDGER_HEAD = f"""
MATCH (b:{Label.BUNDLE} {{id: $id}})
OPTIONAL MATCH (e:{Label.LEDGER_EVENT})
WITH b, e ORDER BY e.seq DESC LIMIT 1
SET b.ledger_head = e.hash
"""
"""The hash of the last ledger event, published with the store: a chain cut short no longer matches it."""


def stamp_bundle(store: Path, spec: StoreSpec) -> None:
    """Write the store's provenance into it, so a bundle passed on alone still states its licence.

    Then every node gets its ``primary_label`` and ``Addressable`` label (schema 2.x), whatever
    builder or hook wrote it.
    """
    props = {
        "title": spec.title,
        "licence": spec.licence,
        "sources": list(spec.sources),
        "schema_version": SCHEMA_VERSION,
        "barid_version": __version__,
        "relate_version": relate.__version__,
    }
    db = _open(store, spec)
    try:
        db.execute(_STAMP, {"id": spec.id, "props": props}).consume()
        db.execute(_LEDGER_HEAD, {"id": spec.id}).consume()
        stamp_labels(db)
    finally:
        db.close()


def _open(store: Path, spec: StoreSpec) -> relate.Connection:
    """Open a working store for writing with its own schema applied (idempotent)."""
    db = open_store(store, schema=False)
    spec.load_schema()(db)
    return db


def _stamp_labels(store: Path, spec: StoreSpec) -> None:
    db = _open(store, spec)
    try:
        stamp_labels(db)
    finally:
        db.close()


def build(store_id: str, *, root: Path | None = None, data_dir: Path | None = None) -> BuildResult:
    """Build one store from scratch and package it as ``stores/<id>.rl``."""
    spec = STORES.get(store_id)
    if spec is None:
        msg = f"unknown store {store_id!r}; known: {', '.join(sorted(STORES))}"
        raise KeyError(msg)
    root = root or repo_root()
    work = root / "stores" / "work" / store_id
    if work.exists():
        shutil.rmtree(work)
    ctx = BuildContext(
        store_id=store_id,
        root=root,
        work_dir=work,
        data_dir=data_dir or root / "data" / "raw",
        params=spec.params,
    )
    counts = dict(spec.load_builder()(ctx))
    for hook in spec.load_hooks():
        _stamp_labels(work, spec)  # each hook (the agent's replay among them) reads a labelled store
        counts |= hook(ctx)
    stamp_bundle(work, spec)
    bundle = clone(work, bundle_path(root, store_id), overwrite=True)
    size = (
        sum(p.stat().st_size for p in bundle.rglob("*") if p.is_file())
        if bundle.is_dir()
        else bundle.stat().st_size
    )
    return BuildResult(store_id=store_id, bundle=bundle, bytes=size, counts=counts)
