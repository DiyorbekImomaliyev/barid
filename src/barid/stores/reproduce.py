"""``make reproduce``: rebuild the site stores from the committed inputs and compare fingerprints.

Each store is built by the same registry build as ``barid stores build``, with a scratch folder
as the repository root, so nothing committed is written over: the work stores, bundles, time
series and reports all land in the scratch folder. The builds read only what is committed:

* the package itself: the scenarios, the queries, the recorded sessions and approvals, and the
  committed calibration reports, read in place;
* the files a build reads under its root (:data:`INPUTS`), copied into the scratch folder: the
  campus scenario the M&V hook opens by path, the query catalogue the twin's preview hook opens
  under the root, and the campus weather drivers (ERA5) every site store is simulated from;
* no download: the data folder is the scratch folder's own, empty ``data/raw``.

A store another one reads (the campus snapshot, whose recorded sessions the full campus replays)
is rebuilt too when it is asked for, and otherwise copied from its committed bundle. Then each
rebuilt store's fingerprint is compared with ``stores/FINGERPRINTS``; when one differs, the
committed and rebuilt graphs are compared node by node to name what changed.
"""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from barid.agent.fingerprint import compare, read_store
from barid.stores.fingerprint import Entry, describe
from barid.stores.registry import STORES, build, build_order, bundle_path, repo_root

__all__ = ["INPUTS", "SITE_STORES", "Reproduced", "prepare", "reproduce"]

SITE_STORES = ("qa-doh-campus-2025", "qa-doh-campus", "qa-doh-hotel")
"""The stores built from committed inputs alone: the two campus cuts and the hotel."""

INPUTS = (
    Path("src") / "barid" / "twin" / "scenarios",
    Path("queries"),
    Path("stores") / "timeseries" / "qa-doh-campus" / "weather.parquet",
)
"""What a site store build reads under its root, relative to the repository."""


@dataclass(frozen=True, slots=True)
class Reproduced:
    """One rebuilt store against its committed line."""

    store_id: str
    expected: Entry | None
    rebuilt: Entry
    seconds: float
    differences: list[str] = field(default_factory=list[str])
    """What differs, group by group and then node by node; empty when the fingerprints match."""

    @property
    def same(self) -> bool:
        return self.expected is not None and self.expected.fingerprint == self.rebuilt.fingerprint


def prepare(scratch: Path, root: Path | None = None) -> None:
    """Make ``scratch`` a build root holding the committed inputs; it must be empty or absent."""
    root = root or repo_root()
    if scratch.exists() and any(scratch.iterdir()):
        msg = f"{scratch} is not empty; reproduce builds only into an empty scratch folder"
        raise FileExistsError(msg)
    for path in INPUTS:
        source, target = root / path, scratch / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copyfile(source, target)
    (scratch / "data" / "raw").mkdir(parents=True, exist_ok=True)


def _needed(store_ids: Sequence[str]) -> list[str]:
    """``store_ids`` and every store they read (``after``), in build order."""
    wanted: set[str] = set()
    todo = list(store_ids)
    while todo:
        store_id = todo.pop()
        if store_id not in wanted:
            wanted.add(store_id)
            todo.extend(STORES[store_id].after)
    return build_order(wanted)


def reproduce(
    store_ids: Sequence[str],
    scratch: Path,
    expected: Mapping[str, Entry],
    *,
    root: Path | None = None,
    on_start: Callable[[str], None] = lambda _: None,
) -> Iterator[Reproduced]:
    """Rebuild ``store_ids`` under ``scratch`` (see :func:`prepare`) and compare each with ``expected``.

    Yields one result per store asked for, as soon as it is built.
    """
    root = root or repo_root()
    unknown = sorted(set(store_ids) - set(STORES))
    if unknown:
        msg = f"unknown store {', '.join(unknown)}; known: {', '.join(sorted(STORES))}"
        raise KeyError(msg)
    prepare(scratch, root)
    for store_id in _needed(store_ids):
        if store_id not in store_ids:
            target = bundle_path(scratch, store_id)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(bundle_path(root, store_id), target)
            continue
        on_start(store_id)
        started = time.perf_counter()
        result = build(store_id, root=scratch, data_dir=scratch / "data" / "raw")
        seconds = time.perf_counter() - started
        entry, _ = describe(result.bundle)
        committed = expected.get(entry.store)
        differences: list[str] = []
        if committed is None or committed.fingerprint != entry.fingerprint:
            differences = _explain(bundle_path(root, store_id), result.bundle, committed)
        yield Reproduced(store_id, committed, entry, seconds, differences)


def _explain(committed: Path, rebuilt: Path, expected: Entry | None) -> list[str]:
    """What differs between the committed bundle and the rebuilt one."""
    if expected is None:
        return [f"{committed.name} has no line in FINGERPRINTS"]
    if not committed.is_file():
        return [f"{committed.name} is not committed, so only its fingerprint can be compared"]
    before, after = read_store(committed), read_store(rebuilt)
    mine = before.fingerprint()
    lines = mine.differences(after.fingerprint()) + compare(before, after)
    if mine.digest != expected.fingerprint:
        lines.insert(0, f"the committed {committed.name} itself no longer matches FINGERPRINTS")
    return lines
