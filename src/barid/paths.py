"""Where Barid's files live, what a store build reads and writes, and how a report is written.

These answers sit in the graph-access layer so that every stage can use them without
importing the store registry, which composes the stages and so sits above all of them.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = ["BuildContext", "bundle_path", "repo_root", "write_report"]


def repo_root() -> Path:
    """The repository root (stores, data and reports live under it)."""
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class BuildContext:
    """Where a builder reads from and writes to."""

    store_id: str
    root: Path
    work_dir: Path
    """Fresh, empty working folder store location (``stores/work/<id>``)."""
    data_dir: Path
    """Downloaded datasets (``data/raw``); may lack a dataset, which the builder reports."""
    params: Mapping[str, str] = field(default_factory=dict[str, str])
    """The spec's :attr:`~barid.stores.registry.StoreSpec.params`, for builders shared by several stores."""

    @property
    def timeseries_dir(self) -> Path:
        """Committed long-form Parquet streams for this store (``stores/timeseries/<id>``)."""
        return self.root / "stores" / "timeseries" / self.store_id

    @property
    def reports_dir(self) -> Path:
        """Where this store's reports go: ``reports/``, except for a snapshot.

        A snapshot (a store with a ``horizon`` param) repeats the full store's reports on a
        shorter period, so its builder and hooks write them beside its work store instead.
        """
        if self.params.get("horizon"):
            return self.work_dir.with_name(f"{self.store_id}-reports")
        return self.root / "reports"


def bundle_path(root: Path, store_id: str) -> Path:
    """The distributable bundle of a store (``stores/<id>.rl``)."""
    return root / "stores" / f"{store_id}.rl"


def write_report(payload: dict[str, Any], json_path: Path, markdown: str) -> None:
    """Write a report as JSON plus a Markdown summary next to it."""
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(payload, indent=2, default=str) + "\n")
    json_path.with_suffix(".md").write_text(markdown)
