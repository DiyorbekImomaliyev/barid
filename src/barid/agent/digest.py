"""Content digests that make a recorded session checkable.

A digest covers only what is a fact about the graph: the columns and rows of a query, or
the payload of a Barid tool. Relate's MCP response also carries timings and a query plan,
which change from run to run, so they are left out. The schema digest drops the ledger's
own labels and relationship types, so a replay still verifies after the harness has added
judgments to the store (and the twin's previews of the cards, written after them), and the
bundle's provenance node, which the store registry stamps after the ledger is written and
just before packaging.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, cast

from barid.schema import Label, Rel

__all__ = [
    "LEDGER_EVENT_ID",
    "LEDGER_LABELS",
    "LEDGER_RELS",
    "PROVENANCE_LABELS",
    "canonical",
    "digest",
    "ledger_free",
    "rows_digest",
    "schema_digest",
    "twin_schema_digest",
]

LEDGER_LABELS = frozenset(
    {Label.JUDGMENT, Label.QUERY_RUN, Label.INTERVENTION, Label.OUTCOME, Label.TWIN_PREVIEW}
)
LEDGER_RELS = frozenset(
    {Rel.ABOUT, Rel.EVIDENCED_BY, Rel.RECOMMENDS, Rel.APPLIED_TO, Rel.VERIFIED_BY, Rel.PREVIEWS}
)
PROVENANCE_LABELS = frozenset({Label.BUNDLE})


def canonical(value: Any) -> str:
    """JSON with sorted keys and no insignificant whitespace: equal values give equal text."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def digest(value: Any) -> str:
    """``sha256:`` plus the hex digest of the canonical JSON of ``value``."""
    return "sha256:" + hashlib.sha256(canonical(value).encode()).hexdigest()


def rows_digest(columns: list[str], rows: list[Any]) -> str:
    """Digest of a query result: its column names and rows, in order."""
    return digest({"columns": columns, "rows": rows})


LEDGER_EVENT_ID = re.compile(r"^E-[A-Z0-9-]+-(\d+)$")
"""A ledger event's id, ``E-<site>-<seq>`` (:class:`barid.agent.audit.LedgerEvent`)."""


def ledger_free(value: Any) -> Any:
    """``value`` with every reference to a ledger event's place in the chain masked.

    A memory row names the ledger event a note comes from: its id, sequence number and hash.
    Those move whenever an earlier event joins the chain (a new session's judgment, a new card),
    though the note, its author and its effect do not. Replay compares this view of such rows, so
    a session that read a card's memory still verifies after the ledger grows. An event id keeps
    its site; an event given as a map keeps its kind and time.
    """
    if isinstance(value, str):
        return LEDGER_EVENT_ID.sub(lambda m: m.group(0)[: m.start(1)] + "#", value)
    if isinstance(value, list):
        return [ledger_free(v) for v in cast("list[Any]", value)]
    if isinstance(value, dict):
        mapping = cast("dict[str, Any]", value)
        if {"seq", "hash"} <= mapping.keys():
            mapping = {k: v for k, v in mapping.items() if k not in {"seq", "hash"}}
        return {k: ledger_free(v) for k, v in mapping.items()}
    return value


def schema_digest(schema: dict[str, Any]) -> str:
    """Digest of ``get_schema`` output with the ledger and provenance removed.

    The ledger grows as the agent works, and the ``Bundle`` node exists only in a packaged
    store, so a session recorded against the bundle must still verify against the work store
    that the build replays it on. Relate lists each label's outgoing relationship types under
    ``relationships``; dropping those labels and the ledger relationship types leaves the
    twin's own schema.
    """
    kept: dict[str, Any] = {}
    for label, entry in schema.items():
        if label in LEDGER_LABELS or label in PROVENANCE_LABELS:
            continue
        if isinstance(entry, dict) and isinstance(entry.get("relationships"), dict):
            rels: dict[str, Any] = entry["relationships"]
            kept[label] = {**entry, "relationships": {k: v for k, v in rels.items() if k not in LEDGER_RELS}}
        else:
            kept[label] = entry
    return digest(kept)


GROWING_LABELS = frozenset(
    {Label.INBOX_ITEM, Label.LEDGER_EVENT, Label.DECISION, Label.FEEDBACK, Label.SEARCH_ENTRY}
)
"""What the agent's and the people's work adds to a store besides the ledger: the cards, the chain,
the decisions and notes, and the search entries that describe them."""


def twin_schema_digest(schema: dict[str, Any]) -> str:
    """Digest of ``get_schema`` output reduced to the twin's own schema.

    :func:`schema_digest` leaves out the ledger; this also leaves out :data:`GROWING_LABELS` and the
    count of ``Addressable``, which every node carries. Those change as sessions, cards and notes
    are added, so a session recorded on a store whose ledger has since grown, or verified on a copy
    of a build's working store, compares this one.
    """
    kept: dict[str, Any] = {}
    for label, entry in schema.items():
        if label in LEDGER_LABELS or label in PROVENANCE_LABELS or label in GROWING_LABELS:
            continue
        if not isinstance(entry, dict):
            kept[label] = entry
            continue
        reduced = {
            k: v
            for k, v in cast("dict[str, Any]", entry).items()
            if k != "count" or label != Label.ADDRESSABLE
        }
        rels = reduced.get("relationships")
        if isinstance(rels, dict):
            reduced["relationships"] = {
                k: v
                for k, v in cast("dict[str, Any]", rels).items()
                if k not in LEDGER_RELS and k != Rel.EXPLAINED_BY
            }
        kept[label] = reduced
    return digest(kept)
