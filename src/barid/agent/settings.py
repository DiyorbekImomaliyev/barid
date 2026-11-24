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
    "CAMPUS_BUNDLE",
    "DEFAULT_MODEL",
    "MODEL_ENV",
    "QUERIES",
    "REPORTS",
    "SESSIONS",
    "AgentSettings",
    "model_from_env",
    "store_label",
]

PACKAGE = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE.parents[2]
SESSIONS = PACKAGE / "sessions"
"""Recorded sessions ship as package data so ``barid agent demo`` works from a wheel."""
QUERIES = REPO_ROOT / "queries"
REPORTS = REPO_ROOT / "reports" / "agent"
CAMPUS_BUNDLE = REPO_ROOT / "stores" / "qa-doh-campus.rl"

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
