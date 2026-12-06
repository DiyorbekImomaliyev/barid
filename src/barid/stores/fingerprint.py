"""``stores/FINGERPRINTS``: the content fingerprint of every committed store, and the check against it.

A fingerprint is a digest of the graph a store holds, not of its file
(:mod:`barid.agent.fingerprint`), so a store rebuilt from the same inputs has the committed
store's fingerprint even though ``relate clone`` never writes the same bytes twice. The file has
one line per committed bundle, with the Relate and schema versions its ``Bundle`` node records::

    qa-doh-campus.rl  sha256:a39c...  13875  15444  1.4.0  2.0.0

``barid stores build`` rewrites the line of each store it builds, ``barid stores fingerprint
--write`` rewrites the whole file from the committed bundles, ``--check`` compares the bundles
with it, and ``make reproduce`` (:mod:`barid.stores.reproduce`) rebuilds the site stores in a
scratch folder and compares them with it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

import relate

from barid.agent.fingerprint import Fingerprint, fingerprint
from barid.paths import repo_root
from barid.schema import Label

__all__ = [
    "FINGERPRINTS",
    "Entry",
    "committed_bundles",
    "describe",
    "read_entries",
    "render",
    "update_entries",
    "write_entries",
]

FINGERPRINTS = repo_root() / "stores" / "FINGERPRINTS"

_HEADER = """\
# The content fingerprint of every committed store: a digest of the graph it holds (its nodes by
# label and key with their properties, its relationships by type and endpoints), not of its file,
# with the Relate and schema versions its Bundle node records. Generated: `barid stores build`
# updates a store's line, `barid stores fingerprint --write` rewrites the file, `--check` compares
# the stores with it and `make reproduce` rebuilds the site stores and compares them.
#
"""
_COLUMNS = ("store", "fingerprint", "nodes", "relationships", "relate", "schema")
_VERSIONS = f"MATCH (b:{Label.BUNDLE}) RETURN b.relate_version AS relate, b.schema_version AS schema LIMIT 1"


@dataclass(frozen=True, slots=True)
class Entry:
    """One line of ``FINGERPRINTS``."""

    store: str
    """The bundle's file name, ``<id>.rl``."""
    fingerprint: str
    nodes: int
    relationships: int
    relate: str
    schema: str

    def cells(self) -> tuple[str, ...]:
        return (
            self.store,
            self.fingerprint,
            str(self.nodes),
            str(self.relationships),
            self.relate,
            self.schema,
        )


def describe(store: Path) -> tuple[Entry, Fingerprint]:
    """A store's line, and its full fingerprint; the store is opened read-only."""
    db = relate.connect(str(store), read_only=True)
    try:
        found = fingerprint(db)
        rows = db.execute(_VERSIONS).fetchall()
    finally:
        db.close()
    versions = dict(rows[0]) if rows else {}
    entry = Entry(
        store.name,
        found.digest,
        found.nodes,
        found.relationships,
        str(versions.get("relate") or "-"),
        str(versions.get("schema") or "-"),
    )
    return entry, found


def committed_bundles(root: Path | None = None) -> list[Path]:
    """Every ``stores/<id>.rl`` of the repository, in name order."""
    return sorted(((root or repo_root()) / "stores").glob("*.rl"))


def read_entries(path: Path = FINGERPRINTS) -> dict[str, Entry]:
    """The lines of a ``FINGERPRINTS`` file by store file name; an absent file has none."""
    if not path.is_file():
        return {}
    entries: dict[str, Entry] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.startswith("#"):
            continue
        cells = line.split()
        if len(cells) != len(_COLUMNS) or not cells[2].isdigit() or not cells[3].isdigit():
            msg = f"{path.name} line {number}: expected {' '.join(_COLUMNS)}"
            raise ValueError(msg)
        entries[cells[0]] = Entry(cells[0], cells[1], int(cells[2]), int(cells[3]), cells[4], cells[5])
    return entries


def render(entries: Iterable[Entry]) -> str:
    """The file's text: the header, then one aligned line per store in name order."""
    rows = [tuple(f"# {_COLUMNS[0]}" if i == 0 else c for i, c in enumerate(_COLUMNS))]
    rows += [e.cells() for e in sorted(entries, key=lambda e: e.store)]
    widths = [max(len(row[i]) for row in rows) for i in range(len(_COLUMNS))]
    lines = [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip() for row in rows
    ]
    return _HEADER + "\n".join(lines) + "\n"


def write_entries(entries: Iterable[Entry], path: Path = FINGERPRINTS) -> None:
    path.write_text(render(entries), encoding="utf-8")


def update_entries(changed: Mapping[str, Entry], path: Path = FINGERPRINTS) -> None:
    """Replace (or add) the lines of the stores in ``changed``, keeping every other line."""
    write_entries({**read_entries(path), **changed}.values(), path)
