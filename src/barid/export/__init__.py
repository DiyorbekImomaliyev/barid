"""Export Relate building stores for the browser explorer (``web/``).

The WASM build of Relate cannot open a store file; data reaches it only through Cypher.
This package turns a store into a small, typed JSONL bundle plus the catalogue and chart
series the explorer needs, within the browser's load budget. See :mod:`barid.export.bundle`
for the layout.
"""

from __future__ import annotations

from barid.export.bundle import FORMAT, ExportOptions, export_connection, export_store
from barid.export.graph import Budget
from barid.export.wire import ExportError

__all__ = ["FORMAT", "Budget", "ExportError", "ExportOptions", "export_connection", "export_store"]
