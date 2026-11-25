"""Where a store came from and how it may be used, as the explorer states it.

The store registry stamps one Bundle node into every packaged store, naming its licence
and its sources. A source is either a dataset id with a committed manifest in
:mod:`barid.data` (``D005``) or a file Barid authored. For a dataset, the bundle carries
the manifest's title, citation and licence, and the attribution lines its redistribution
terms require, so the explorer can show them without knowing any dataset itself.

The licence a bundle shows comes from the Bundle node. A Site's own ``licence`` is used
only for a store that has no Bundle node (an older store, or one not built by the registry).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

import relate

from barid.data.registry import DATASETS, Dataset
from barid.export.wire import ExportError, JsonValue
from barid.schema import Label

__all__ = [
    "BundleFacts",
    "LicenceFrom",
    "attribution_lines",
    "read_bundle",
    "required_attributions",
    "source_entries",
]

LicenceFrom = Literal["bundle", "site", "export option"]
"""Where the licence a bundle shows was read from."""

_BUNDLE = (
    f"MATCH (b:`{Label.BUNDLE}`) "
    "RETURN b.id AS id, b.title AS title, b.licence AS licence, b.sources AS sources "
    "ORDER BY id LIMIT 10"
)
_DATASET_ID = re.compile(r"D\d{3}")
# "... may be committed with the attributions 'A' and 'B'.": the quoted phrases after the word.
_ATTRIBUTION_LIST = re.compile(
    r"\battributions?\s+((?:'[^']+'(?:\s*,\s*(?:and\s+)?|\s+and\s+)?)+)", re.IGNORECASE
)
_QUOTED = re.compile(r"'([^']+)'")


@dataclass(frozen=True, slots=True)
class BundleFacts:
    """The Bundle node the store registry wrote into a store."""

    id: str
    title: str | None
    licence: str
    sources: tuple[str, ...] = field(default=())


def read_bundle(db: relate.Connection) -> BundleFacts | None:
    """The store's Bundle node, or ``None`` for a store the registry did not package."""
    rows = [dict(row) for row in db.execute(_BUNDLE).fetchall()]
    if not rows:
        return None
    if len(rows) > 1:
        ids = ", ".join(str(row["id"]) for row in rows)
        msg = f"the store has {len(rows)} Bundle nodes ({ids}); its licence would be ambiguous"
        raise ExportError(msg)
    row = rows[0]
    if not row["licence"]:
        msg = f"Bundle {row['id']!r} states no licence"
        raise ExportError(msg)
    return BundleFacts(
        id=str(row["id"]),
        title=row["title"],
        licence=str(row["licence"]),
        sources=tuple(str(source) for source in row["sources"] or ()),
    )


def required_attributions(dataset: Dataset) -> list[str]:
    """The attribution lines a dataset's redistribution terms quote, in the order given.

    A manifest that asks for attribution without quoting a line (``"... with attribution."``)
    is attributed by its citation, so it yields nothing here.
    """
    lines: list[str] = []
    for match in _ATTRIBUTION_LIST.finditer(dataset.redistribution):
        lines.extend(phrase.strip() for phrase in _QUOTED.findall(match.group(1)))
    return lines


def attribution_lines(sources: tuple[str, ...]) -> list[str]:
    """Every attribution line the cited datasets require, each once, in citation order."""
    lines = [
        line
        for source in sources
        if (dataset := DATASETS.get(source)) is not None
        for line in required_attributions(dataset)
    ]
    return list(dict.fromkeys(lines))


def source_entries(sources: tuple[str, ...]) -> list[dict[str, JsonValue]]:
    """One entry per Bundle source: a dataset with its manifest's terms, or an authored file."""
    entries: list[dict[str, JsonValue]] = []
    for source in sources:
        if not _DATASET_ID.fullmatch(source):
            entries.append({"id": source, "kind": "file"})
            continue
        dataset = DATASETS.get(source)
        if dataset is None:
            msg = f"the store cites dataset {source}, which has no manifest in barid.data"
            raise ExportError(msg)
        entries.append(
            {
                "id": dataset.id,
                "kind": "dataset",
                "title": dataset.title,
                "homepage": dataset.homepage,
                "citation": dataset.citation,
                "licence": dataset.variant().licence,
                "attributions": required_attributions(dataset),
            }
        )
    return entries
