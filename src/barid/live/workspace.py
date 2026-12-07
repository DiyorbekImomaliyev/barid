"""The live run's working folder: its own copy of a store and of its series, never the committed ones.

Layout of ``<root>/`` (by default ``stores/work/live/<store id>/``, which git ignores)::

    <store id>/                  the live store: a folder store cloned from stores/<store id>.rl
    timeseries/<store id>/       the store's committed series, copied, and live/ with the segments
    rejects/  late/              dead letters, one JSON Lines file per flush
    commands/pending|applied|refused/
                                 the command queue (barid.live.applier)
    notices/notices.jsonl        every notice of a card that needs a person (barid.live.notices)
    workspace.json               which bundle it was made from, and that bundle's SHA-256

A folder store, not a ``.rl`` file: Relate lets readers open a folder store while its one
writer has it (``relate serve --read-only=live``, ``barid live status``, ``barid export``); a
single-file store refuses them. The committed bundle is only read, by ``relate clone``.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from barid.paths import repo_root
from barid.store import clone

__all__ = ["DEFAULT_ROOT", "Workspace", "WorkspaceError", "sha256"]

DEFAULT_ROOT = Path("stores") / "work" / "live"
_MANIFEST = "workspace.json"


class WorkspaceError(RuntimeError):
    """The working folder is missing, or is not one this command made."""


def sha256(path: Path) -> str:
    """SHA-256 of a file, or of every file under a folder (by relative path)."""
    digest = hashlib.sha256()
    files = [path] if path.is_file() else sorted(p for p in path.rglob("*") if p.is_file())
    for file in files:
        if file != path:
            digest.update(file.relative_to(path).as_posix().encode())
        digest.update(file.read_bytes())
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class Workspace:
    root: Path
    store_id: str

    @property
    def store(self) -> Path:
        return self.root / self.store_id

    @property
    def series(self) -> Path:
        return self.root / "timeseries" / self.store_id

    @property
    def segments(self) -> Path:
        return self.series / "live"

    @property
    def rejects(self) -> Path:
        return self.root / "rejects"

    @property
    def late(self) -> Path:
        return self.root / "late"

    @property
    def commands(self) -> Path:
        return self.root / "commands"

    @property
    def notices(self) -> Path:
        return self.root / "notices"

    @classmethod
    def default_root(cls, store_id: str) -> Path:
        return repo_root() / DEFAULT_ROOT / store_id

    @classmethod
    def create(
        cls, root: Path, store_id: str, *, stores: Path | None = None, fresh: bool = False
    ) -> Workspace:
        """Make the working folder from ``stores/<store_id>.rl`` (or a folder store of that name).

        An existing folder made from the same store is reused (the run resumes); ``fresh``
        starts it again from the committed store.
        """
        stores = stores or repo_root() / "stores"
        if root.exists():
            if not fresh:
                found = cls.open(root)
                if found.store_id != store_id:
                    msg = f"{root} holds the live copy of {found.store_id}, not {store_id}"
                    raise WorkspaceError(msg)
                return found
            shutil.rmtree(root)
        bundle = stores / f"{store_id}.rl"
        if not bundle.exists():
            bundle = stores / store_id
        series = stores / "timeseries" / store_id
        if not bundle.exists() or not series.is_dir():
            msg = f"no committed store {store_id} with its series under {stores}"
            raise WorkspaceError(msg)
        space = cls(root, store_id)
        root.mkdir(parents=True)
        if bundle.is_file():
            clone(bundle, space.store)
        else:
            shutil.copytree(bundle, space.store)
        shutil.copytree(series, space.series, ignore=shutil.ignore_patterns("live"))
        manifest = {"store": store_id, "bundle": bundle.name, "bundle_sha256": sha256(bundle)}
        (root / _MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        return space

    @classmethod
    def open(cls, root: Path) -> Workspace:
        manifest = root / _MANIFEST
        if not manifest.is_file():
            msg = f"{root} is not a live working folder (no {_MANIFEST}); run barid live run first"
            raise WorkspaceError(msg)
        return cls(root, str(json.loads(manifest.read_text())["store"]))
