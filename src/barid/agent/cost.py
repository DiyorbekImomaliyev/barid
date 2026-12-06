"""What a model call costs: the list prices the agent's models are billed at, and the arithmetic.

The SDK reports a session's total (``ResultMessage.total_cost_usd``); this module turns token
counts into dollars where the SDK gives only tokens: one turn of a session (so each tool call can
carry the cost of the turn that asked for it) and the estimate of a session not yet recorded
(:mod:`barid.agent.recording`).

**The prices.** Anthropic's list prices per million tokens, from Anthropic's public pricing page
(https://platform.claude.com/docs/en/about-claude/pricing, as read 2026-11-03). The Claude Code
CLI the SDK drives writes its prompt cache with the one-hour lifetime, billed at twice the input
price; reads are a tenth of it, except where the price list states otherwise.
:data:`SIDE_CALL_USD` is the CLI's own small call per session. Checked, not assumed: the six
sessions recorded on 2026-11-25 cost exactly ``tokens x PRICES["claude-opus-5-5"] + SIDE_CALL_USD``
(``tests/agent/test_cost.py`` holds every committed session to it), so a change of price or of
caching shows up as a failing test.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

__all__ = [
    "MAX_OUTPUT_TOKENS",
    "PRICES",
    "PRICES_SOURCE",
    "SIDE_CALL_USD",
    "Price",
    "price_of",
    "tokens_cost",
    "turn_ceiling",
    "turn_cost",
]


@dataclass(frozen=True, slots=True)
class Price:
    """USD per million tokens."""

    input: float
    output: float
    cache_write: float
    """A one-hour cache write, the lifetime the CLI uses: twice the input price."""
    cache_read: float


PRICES_SOURCE = (
    "Anthropic's public pricing page (platform.claude.com/docs/en/about-claude/pricing), read 2026-11-03"
)

PRICES: dict[str, Price] = {  # USD per million tokens, from PRICES_SOURCE
    "claude-opus-5-5": Price(input=4.00, output=20.00, cache_write=8.00, cache_read=0.20),
    "claude-sonnet-5-5": Price(input=2.00, output=10.00, cache_write=4.00, cache_read=0.10),
    "claude-haiku-5-5": Price(input=0.10, output=0.50, cache_write=0.20, cache_read=0.01),
}
"""The allowed models (:data:`barid.agent.settings.ALLOWED_MODELS`). Haiku's prices hold for prompts
up to 100,000 tokens, which a session stays under. Only the Opus row is checked against billed
sessions; the acceptance checks compare each new session's cost at these prices with what the SDK
reports and flag a difference above one cent."""

SIDE_CALL_USD = 0.00013
"""What the CLI spends per session outside the model's turns: the difference between each recorded
total and its tokens at list price, the same in all six recordings."""

MAX_OUTPUT_TOKENS = 16_000
"""The most one turn may write, thinking included, passed to the CLI as ``CLAUDE_CODE_MAX_OUTPUT_TOKENS``
(the CLI lowers its own limit to it, never raises it). A whole recorded session wrote 3,706 to 7,317,
so a turn never needs more; it bounds what the turn that crosses a budget cap can add."""


def price_of(model: str) -> Price:
    try:
        return PRICES[model]
    except KeyError:
        msg = f"no price for model {model!r}; known: {', '.join(PRICES)}"
        raise ValueError(msg) from None


def tokens_cost(
    model: str, *, input_tokens: float, output_tokens: float, cache_write: float, cache_read: float
) -> float:
    """USD for these token counts at ``model``'s list price."""
    p = price_of(model)
    written = input_tokens * p.input + output_tokens * p.output + cache_write * p.cache_write
    return (written + cache_read * p.cache_read) / 1_000_000


def turn_cost(model: str, usage: Mapping[str, Any]) -> float:
    """USD of one turn from the API's usage block (``input_tokens``, ``cache_read_input_tokens``, ...)."""
    return tokens_cost(
        model,
        input_tokens=float(usage.get("input_tokens") or 0),
        output_tokens=float(usage.get("output_tokens") or 0),
        cache_write=float(usage.get("cache_creation_input_tokens") or 0),
        cache_read=float(usage.get("cache_read_input_tokens") or 0),
    )


def turn_ceiling(model: str, *, context_tokens: int, new_tokens: int) -> float:
    """The most one turn can cost: ``context_tokens`` read from the cache, ``new_tokens`` written to
    it (the largest tool result a turn can take in), and :data:`MAX_OUTPUT_TOKENS` written out.

    A budget cap is checked after each turn, so a session ends at most one turn past it: this is
    that turn's bound.
    """
    return tokens_cost(
        model,
        input_tokens=0,
        output_tokens=MAX_OUTPUT_TOKENS,
        cache_write=new_tokens,
        cache_read=context_tokens,
    )
