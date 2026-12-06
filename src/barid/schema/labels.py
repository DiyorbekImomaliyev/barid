"""The two labelling facts every node carries: ``primary_label`` and the ``Addressable`` label.

Label order is not stable once a node carries two labels (``:GuestRoom:Room``,
``:Fault:Finding``, and every named node is also ``:Addressable``), so ``labels(n)[0]`` cannot
say what a node is. Each node therefore states it in ``primary_label``: its most specific Barid
label, never an umbrella one. Every node with an id also carries ``Addressable``, whose key in
the graph type makes an id unique across labels and turns an id lookup into one index seek,
except the nodes that describe the twin rather than belong to it (:data:`NOT_ADDRESSABLE`).

Both facts follow from a node's labels alone, so :func:`stamp_labels` writes them in one pass
for a whole store: a builder calls it once its graph is written, and a writer that adds nodes to
a finished store may set them itself. ``queries/checks`` (``primary_label``,
``addressable_missing``) proves the result on every store.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from barid.schema.vocabulary import Label

if TYPE_CHECKING:
    from relate import Connection

__all__ = ["NOT_ADDRESSABLE", "PRIMARY_LABELS", "UMBRELLA_LABELS", "primary_label", "stamp_labels"]

UMBRELLA_LABELS = frozenset({Label.FINDING, Label.ADDRESSABLE})
"""Labels that group nodes of several kinds; never a node's primary label."""

NOT_ADDRESSABLE = frozenset({Label.BUNDLE, Label.SEARCH_ENTRY})
"""Labels of nodes that have an id but are not part of the twin, so are never ``Addressable``: the
store's provenance, and the search entries written from the twin's nodes."""

PRIMARY_LABELS: tuple[Label, ...] = (
    Label.GUEST_ROOM,  # before Room: a guest room is a room of a more specific kind
    *(label for label in Label if label is not Label.GUEST_ROOM and label not in UMBRELLA_LABELS),
)
"""Every vocabulary label that can be primary, most specific first."""


def primary_label(labels: list[str] | tuple[str, ...] | frozenset[str]) -> str | None:
    """The primary label of a node with these labels, as :func:`stamp_labels` decides it.

    The first vocabulary label in :data:`PRIMARY_LABELS` order; else the node's only
    non-umbrella label; else ``None`` (the node is ambiguous and the check reports it).
    """
    for label in PRIMARY_LABELS:
        if label in labels:
            return label
    own = [label for label in labels if label not in UMBRELLA_LABELS]
    return own[0] if len(own) == 1 else None


_STAMP_PRIMARY = """
MATCH (n) WHERE n.primary_label IS NULL
WITH n, [label IN $order WHERE label IN labels(n)] AS known,
     [label IN labels(n) WHERE NOT label IN $umbrella] AS own
WITH n, CASE WHEN size(known) > 0 THEN known[0] WHEN size(own) = 1 THEN own[0] END AS primary
WHERE primary IS NOT NULL
SET n.primary_label = primary
RETURN count(n) AS n
"""

_STAMP_ADDRESSABLE = f"""
MATCH (n) WHERE n.id IS NOT NULL AND NOT n:`{Label.ADDRESSABLE}`
  {" ".join(f"AND NOT n:`{label}`" for label in sorted(NOT_ADDRESSABLE))}
SET n:`{Label.ADDRESSABLE}`
RETURN count(n) AS n
"""


def stamp_labels(db: Connection) -> int:
    """Give every node its missing ``primary_label`` and ``Addressable`` label. Idempotent.

    A ``primary_label`` already set is kept, so a writer's own choice stands (and the
    ``primary_label`` check judges it). Adding ``Addressable`` to two nodes with the same id
    fails on the graph type's key, so an ambiguous id stops the build instead of reaching the
    agent. Returns the number of labels written (a primary label and an Addressable each count).
    """
    order = [str(label) for label in PRIMARY_LABELS]
    umbrella = sorted(str(label) for label in UMBRELLA_LABELS)
    primary = db.execute(_STAMP_PRIMARY, {"order": order, "umbrella": umbrella}).single()
    addressable = db.execute(_STAMP_ADDRESSABLE).single()
    return int(primary["n"]) + int(addressable["n"])
