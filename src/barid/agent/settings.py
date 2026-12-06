"""Where the agent looks and which model it runs.

The model is configurable so development can use a cheaper one, but only from a short
allow-list: a recorded session names its model, and the ledger's accuracy query groups by
it, so an arbitrary string would make those numbers incomparable.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

__all__ = [
    "ALLOWED_MODELS",
    "APPROVALS",
    "CAMPUS_BUNDLE",
    "CAMPUS_STORES",
    "DEFAULT_MODEL",
    "HOTEL_BUNDLE",
    "LEDGER_STORES",
    "MODEL_ENV",
    "QUERIES",
    "REPORTS",
    "SESSIONS",
    "SNAPSHOT",
    "AgentSettings",
    "model_from_env",
    "store_label",
]

PACKAGE = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE.parents[2]
SESSIONS = PACKAGE / "sessions"
"""Recorded sessions ship as package data so ``barid agent demo`` works from a wheel."""
APPROVALS = PACKAGE / "approvals.yaml"
"""The approvals every build of the campus stores applies (:mod:`barid.agent.approvals`)."""
QUERIES = REPO_ROOT / "queries"
REPORTS = REPO_ROOT / "reports" / "agent"
SNAPSHOT = REPO_ROOT / "stores" / "qa-doh-campus-2025.rl"
"""The campus as it stood on 2025-12-31: what ask, record, replay, demo and eval run against."""
CAMPUS_BUNDLE = REPO_ROOT / "stores" / "qa-doh-campus.rl"
"""The campus through 2026-10-31, where approved work orders are measured and graded: what the
ledger command and the demo's closing trail read."""
CAMPUS_STORES = (SNAPSHOT, CAMPUS_BUNDLE)
"""Both carry the sessions' ledger, so they are shipped together."""
HOTEL_BUNDLE = REPO_ROOT / "stores" / "qa-doh-hotel.rl"
"""The hotel: its own ledger chain, and the judgments of the sessions recorded against it."""
LEDGER_STORES = (*CAMPUS_STORES, HOTEL_BUNDLE)
"""Every committed store with a ledger chain: what the audit commands check by default."""

MODEL_ENV = "BARID_AGENT_MODEL"
DEFAULT_MODEL = "claude-opus-5-5"
"""Recorded and judged runs use the most capable model."""
ALLOWED_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")


def model_from_env() -> str:
    """The model named by ``BARID_AGENT_MODEL``, or the default; anything else is refused."""
    model = os.environ.get(MODEL_ENV, "").strip() or DEFAULT_MODEL
    if model not in ALLOWED_MODELS:
        msg = f"{MODEL_ENV}={model!r} is not one of {', '.join(ALLOWED_MODELS)}"
        raise ValueError(msg)
    return model


@dataclass(frozen=True, slots=True)
class AgentSettings:
    """Limits of one live session. The budget and turn caps bound what a runaway loop costs."""

    model: str = DEFAULT_MODEL
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    max_turns: int = 40
    max_budget_usd: float = 3.0
    explore: bool = False


def store_label(store: Path) -> str:
    """The store path as recorded: relative to the repository when it lies inside it."""
    resolved = store.resolve()
    return str(resolved.relative_to(REPO_ROOT)) if resolved.is_relative_to(REPO_ROOT) else str(store)
