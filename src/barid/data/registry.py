"""The datasets Barid uses: where each file comes from, its licence, and its pinned checksums.

One committed manifest per dataset (``src/barid/data/manifests/D00x.json``) is the source
of truth. A manifest names one or more *variants* (BDG2 exists as the CC BY 4.0 Zenodo
v1.0 release and as a later, CC BY-SA, GitHub commit) and, for each, every file with how
to obtain it:

``http``
    a direct, version-pinned download;
``zip``
    one member of a remote archive, read with HTTP range requests;
``derived``
    produced locally from other files of the same variant by a deriver in
    :mod:`barid.data.derive` (an API response converted to CSV);
``external``
    obtained with another tool (the command is in the note); Barid only verifies it.

A file that is present and matches its pins is never obtained again. ``volatile`` files
(API responses that the provider may re-serialise, extracts that are not byte-stable)
pin the copy Barid was built with: a different copy is reported as ``changed`` and kept,
not treated as corrupt.
"""

from __future__ import annotations

import json
import zipfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from barid.data.remote import ChecksumError, Digest, check, download, extract_member, remote_zip

__all__ = [
    "DATASETS",
    "DataFile",
    "Dataset",
    "Deriver",
    "FileStatus",
    "Variant",
    "fetch",
    "load_datasets",
    "present_variant",
    "verify",
]

Method = Literal["http", "zip", "derived", "external"]
Status = Literal["ok", "fetched", "changed", "missing", "mismatch", "external"]
FAILED: frozenset[Status] = frozenset({"missing", "mismatch", "external"})
"""Statuses that leave a dataset unusable as pinned."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class DataFile(_Model):
    """One file of a dataset variant, and how to obtain and check it."""

    path: str
    """Path below the dataset directory ``data/raw/<id>_<slug>/``."""
    method: Method
    url: str = ""
    member: str | None = None
    """Archive member name, for ``zip`` files."""
    bytes: int | None = None
    sha256: str | None = None
    md5: str | None = None
    crc32: int | None = None
    volatile: bool = False
    derive: str | None = None
    """Name of the deriver in :data:`barid.data.derive.DERIVERS`, for ``derived`` files."""
    inputs: tuple[str, ...] = ()
    """Paths, in the same variant, that a ``derived`` file is made from."""
    note: str = ""

    @property
    def pins(self) -> Digest:
        return Digest(bytes=self.bytes, sha256=self.sha256, md5=self.md5, crc32=self.crc32)


class Variant(_Model):
    """One published copy of a dataset; variants differ in source, licence or content."""

    licence: str
    source: str
    note: str = ""
    files: tuple[DataFile, ...] = Field(min_length=1)


class Dataset(_Model):
    """A dataset as committed in its manifest."""

    id: str
    slug: str
    title: str
    homepage: str
    citation: str
    redistribution: str
    """What may be committed from this dataset; reviewers check committed artefacts against it."""
    default_variant: str
    variants: dict[str, Variant] = Field(min_length=1)

    @property
    def directory_name(self) -> str:
        return f"{self.id}_{self.slug}"

    def variant(self, name: str | None = None) -> Variant:
        key = name or self.default_variant
        if key not in self.variants:
            msg = f"{self.id}: unknown variant {key!r}; known: {', '.join(sorted(self.variants))}"
            raise KeyError(msg)
        return self.variants[key]

    def total_bytes(self, variant: str | None = None) -> int:
        return sum(f.bytes or 0 for f in self.variant(variant).files)


def load_datasets() -> dict[str, Dataset]:
    """Every committed manifest, by dataset id."""
    folder = resources.files("barid.data").joinpath("manifests")
    found: dict[str, Dataset] = {}
    for entry in sorted(folder.iterdir(), key=lambda e: e.name):
        if entry.name.endswith(".json"):
            dataset = Dataset.model_validate(json.loads(entry.read_text(encoding="utf-8")))
            found[dataset.id] = dataset
    return found


DATASETS: dict[str, Dataset] = load_datasets()


@dataclass(frozen=True)
class FileStatus:
    """The outcome for one file of a verify or fetch run."""

    path: str
    status: Status
    detail: str = ""


def _state(path: Path, spec: DataFile, *, quick: bool) -> FileStatus:
    if not path.is_file():
        return FileStatus(spec.path, "missing")
    if quick:
        size = path.stat().st_size
        if spec.bytes is None or size == spec.bytes:
            return FileStatus(spec.path, "ok")
        return FileStatus(
            spec.path, "changed" if spec.volatile else "mismatch", f"{size} B, pinned {spec.bytes}"
        )
    try:
        check(path, spec.pins)
    except ChecksumError as err:
        return FileStatus(spec.path, "changed" if spec.volatile else "mismatch", str(err))
    return FileStatus(spec.path, "ok")


def present_variant(dataset: Dataset, raw_root: Path) -> str | None:
    """The variant whose files are all present at their pinned sizes (default first), if any.

    Sizes are enough to tell BDG2's two variants apart and cost no hashing; ``verify`` then
    checks the chosen variant in full.
    """
    directory = raw_root / dataset.directory_name
    names = [dataset.default_variant, *sorted(set(dataset.variants) - {dataset.default_variant})]
    for name in names:
        files = dataset.variants[name].files
        if all(_state(directory / f.path, f, quick=True).status == "ok" for f in files):
            return name
    return None


def _chosen(dataset: Dataset, raw_root: Path, variant: str | None) -> Variant:
    return dataset.variant(variant or present_variant(dataset, raw_root))


def verify(
    dataset: Dataset, raw_root: Path, *, variant: str | None = None, quick: bool = False
) -> Iterator[FileStatus]:
    """Check every file of a variant (the one on disk, else the default) against its pins.

    ``quick`` compares sizes only, for a fast "is everything there" check.
    """
    directory = raw_root / dataset.directory_name
    for spec in _chosen(dataset, raw_root, variant).files:
        yield _state(directory / spec.path, spec, quick=quick)


Deriver = Callable[[Path, DataFile], None]


class _Archives:
    """Remote archives opened lazily, once per run, and only if a member is needed."""

    def __init__(self) -> None:
        self._open: dict[str, zipfile.ZipFile] = {}

    def get(self, url: str) -> zipfile.ZipFile:
        if url not in self._open:
            self._open[url] = remote_zip(url)
        return self._open[url]

    def close(self) -> None:
        for archive in self._open.values():
            archive.close()


def _obtain(spec: DataFile, directory: Path, derivers: Mapping[str, Deriver], archives: _Archives) -> None:
    path = directory / spec.path
    pins = Digest() if spec.volatile else spec.pins
    if spec.method == "http":
        download(spec.url, path, pins)
    elif spec.method == "zip":
        if spec.member is None:
            msg = f"{spec.path}: zip file without a member"
            raise ValueError(msg)
        extract_member(archives.get(spec.url), spec.member, path, pins)
    else:
        deriver = derivers.get(spec.derive or "")
        if deriver is None:
            msg = f"{spec.path}: no deriver {spec.derive!r}"
            raise KeyError(msg)
        deriver(directory, spec)
        check(path, pins)


def fetch(
    dataset: Dataset,
    raw_root: Path,
    derivers: Mapping[str, Deriver],
    *,
    variant: str | None = None,
) -> Iterator[FileStatus]:
    """Obtain every missing or broken file of a variant; leave verified files untouched.

    Without ``variant``, a variant already complete on disk is kept (switching variants is
    an explicit choice); otherwise the default variant is fetched. Files are processed in
    manifest order, so a derived file's inputs are obtained before it.
    """
    directory = raw_root / dataset.directory_name
    archives = _Archives()
    try:
        for spec in _chosen(dataset, raw_root, variant).files:
            state = _state(directory / spec.path, spec, quick=False)
            if state.status in {"ok", "changed"}:
                yield state
            elif spec.method == "external":
                yield FileStatus(spec.path, "external", spec.note)
            else:
                _obtain(spec, directory, derivers, archives)
                # Pinned files were checked while being written; a volatile one may differ.
                detail = _state(directory / spec.path, spec, quick=False).detail if spec.volatile else ""
                yield FileStatus(spec.path, "fetched", detail)
    finally:
        archives.close()
