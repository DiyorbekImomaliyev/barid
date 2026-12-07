"""Consent before a paid call: every command that can reach a model goes through here.

A command that spends money builds a :class:`PaidCall`, then calls :func:`require_credentials`
and :func:`require_consent` before its first request::

    call = PaidCall(model=model, sessions=1, max_usd=budget, expected_usd=median_cost)
    require_credentials(logged_in=auth_status)
    require_consent(call, yes=yes)

The user sees the model, the expected and the maximum cost, and agrees or not. With ``--yes``
the prompt is skipped; with no terminal and no ``--yes`` the command is refused (exit 4) and
nothing is sent. With no credentials the command is refused with three lines on how to set
one, and the note that ``barid demo`` needs none. Nothing here touches the network.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Final

import typer
from rich.console import Console

from barid.errors import EXIT_MISSING, EXIT_REFUSED, fail

__all__ = ["API_KEY_ENV", "PaidCall", "YesOption", "require_consent", "require_credentials"]

API_KEY_ENV: Final = "ANTHROPIC_API_KEY"

YesOption = Annotated[
    bool, typer.Option("--yes", "-y", help="Agree to the cost shown and skip the question.")
]
"""The option every paid command carries, so the flag is spelled the same everywhere."""

_err = Console(stderr=True, highlight=False)


@dataclass(frozen=True, slots=True)
class PaidCall:
    """What a command is about to spend: shown to the user before the first request."""

    model: str
    sessions: int = 1
    max_usd: float = 0.0
    """The most one session may cost (its budget cap), in US dollars."""
    expected_usd: float | None = None
    """What one session usually costs, from recorded sessions; ``None`` when no figure exists."""
    basis: str = ""
    """Where the expected figure comes from, e.g. ``median of 6 recorded sessions``."""
    total_cap_usd: float | None = None
    """For a run of sessions under a total cap: no session starts that could pass it."""
    hard_max_usd: float | None = None
    """For such a run: the most it can spend (the total cap and one turn past it)."""

    @property
    def total_max_usd(self) -> float:
        return self.max_usd * self.sessions if self.hard_max_usd is None else self.hard_max_usd

    @property
    def total_expected_usd(self) -> float | None:
        return None if self.expected_usd is None else self.expected_usd * self.sessions

    def lines(self) -> list[str]:
        """The cost block, one fact per line."""
        plural = "s" if self.sessions != 1 else ""
        if self.expected_usd is None:
            expected = "no recorded figure for this model"
        else:
            note = f" ({self.basis})" if self.basis else ""
            expected = f"about ${self.total_expected_usd:.2f}{note}"
        return [
            "This calls a model and costs money.",
            f"  model     {self.model}",
            f"  sessions  {self.sessions} session{plural}",
            f"  expected  {expected}",
            f"  maximum   ${self.total_max_usd:.2f} ({self._caps()})",
        ]

    def _caps(self) -> str:
        if self.total_cap_usd is None:
            return f"${self.max_usd:.2f} per session, the --budget cap"
        return (
            f"${self.max_usd:.2f} per session; no session starts that could pass the "
            f"${self.total_cap_usd:.2f} total cap"
        )


def _interactive() -> bool:
    return sys.stdin.isatty()


def require_credentials(*, logged_in: Callable[[], bool]) -> None:
    """Refuse, in three lines, when no model credentials are found.

    ``ANTHROPIC_API_KEY`` counts without a check; otherwise ``logged_in`` (the Claude Code login
    check) decides.
    """
    if os.environ.get(API_KEY_ENV, "").strip() or logged_in():
        return
    fail(
        "no model credentials found",
        f"{API_KEY_ENV} is not set and Claude Code is not logged in",
        f"export {API_KEY_ENV}=... or run `claude auth login`; `barid demo` replays a recorded "
        "session and needs neither",
        code=EXIT_MISSING,
    )


def require_consent(call: PaidCall, *, yes: bool = False) -> None:
    """Show the cost and get agreement before the first paid request, or stop with exit code 4.

    The cost block is printed in every case, so a script log records what was agreed to.
    """
    for line in call.lines():
        _err.print(line, markup=False)
    if yes:
        _err.print("Agreed with --yes.", markup=False)
        return
    if not _interactive():
        fail(
            "this command costs money and there is no terminal to ask on",
            "a paid call needs a yes, and standard input is not a terminal",
            "check the cost above, then run again with --yes",
            code=EXIT_REFUSED,
        )
    if not typer.confirm("Go ahead?", default=False, err=True):
        fail(
            "not agreed",
            "you answered no; nothing was sent",
            "run again and answer y, or pass --yes",
            code=EXIT_REFUSED,
        )
