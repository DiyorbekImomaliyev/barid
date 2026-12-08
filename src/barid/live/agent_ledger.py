"""The agent's ledger hooks, composed with the twin's previews.

A store build verifies each session recorded against it on a copy brought to what the session saw
(:func:`barid.agent.build.ledger_from_sessions`). A session may have read the twin's preview of a
fix (``whatif_preview``), which the preview hook writes after the ledger; the agent never imports
the simulator, so this composition layer hands it the previews writer
(:mod:`barid.live.whatif`, cached, so the copy costs no second simulation).

The hooks live here, not in :mod:`barid.live.whatif`: a preview's key digests that module's own
source, so an edit there would re-key every stored preview and every recorded read of one.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from barid.agent.build import write_agent_ledger, write_hotel_agent_ledger
from barid.live.whatif import _write_store_previews  # pyright: ignore[reportPrivateUsage]
from barid.paths import BuildContext

__all__ = ["write_campus_ledger", "write_hotel_ledger"]


def write_campus_ledger(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook: :func:`barid.agent.build.write_agent_ledger`, verified on a copy with previews."""

    def previews(copy: Path) -> object:
        return _write_store_previews(replace(ctx, work_dir=copy), "campus")

    return write_agent_ledger(ctx, previews=previews)


def write_hotel_ledger(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook on the hotel: :func:`barid.agent.build.write_hotel_agent_ledger`, likewise."""

    def previews(copy: Path) -> object:
        return _write_store_previews(replace(ctx, work_dir=copy), "hotel")

    return write_hotel_agent_ledger(ctx, previews=previews)
