"""The errors a user of the ``barid`` command can meet, and the exit code of each.

Every failure the command line reports has three parts: what failed, why, and what to do next.
Raise one of the classes below from any command and ``barid`` prints it as three lines and exits
with the class's code; nothing else reaches the terminal (set ``BARID_DEBUG=1`` for the traceback)::

    error: no store at stores/qa-doh-campus.rl
      why: the bundle is missing, or the path is misspelled
      next: run `barid stores list` to see the registered stores

Exit codes (also in ``docs/cli.md``):

====  =====================================================================
 0    ok
 1    a check failed: the command ran and found something wrong
 2    usage: a wrong option or argument (Click's own code)
 3    missing data, store or credentials
 4    refused: a paid call not agreed to, or an unsafe request
====  =====================================================================
"""

from __future__ import annotations

import os
from typing import Final, NoReturn

import typer

__all__ = [
    "DEBUG_ENV",
    "EXIT_CHECK_FAILED",
    "EXIT_MISSING",
    "EXIT_OK",
    "EXIT_REFUSED",
    "EXIT_USAGE",
    "BaridError",
    "CheckFailedError",
    "MissingError",
    "RefusedError",
    "UsageError",
    "debug_enabled",
    "fail",
]

EXIT_OK: Final = 0
EXIT_CHECK_FAILED: Final = 1
EXIT_USAGE: Final = 2
EXIT_MISSING: Final = 3
EXIT_REFUSED: Final = 4

DEBUG_ENV: Final = "BARID_DEBUG"


def debug_enabled() -> bool:
    """Whether ``BARID_DEBUG=1``: errors then show their traceback instead of three lines."""
    return os.environ.get(DEBUG_ENV, "") == "1"


class BaridError(Exception):
    """A failure with a message for the user: what failed, why, and what to do next."""

    exit_code: int = EXIT_CHECK_FAILED

    def __init__(self, what: str, why: str, fix: str) -> None:
        super().__init__(what)
        self.what = what
        self.why = why
        self.fix = fix

    def show(self) -> None:
        """Print the three lines on standard error."""
        for line in self.lines():
            typer.echo(line, err=True)

    def lines(self) -> tuple[str, str, str]:
        """The three lines shown to the user."""
        return (f"error: {self.what}", f"  why: {self.why}", f"  next: {self.fix}")


class CheckFailedError(BaridError):
    """The command ran, and a check, gate or verification it performs failed (exit 1)."""

    exit_code = EXIT_CHECK_FAILED


class UsageError(BaridError):
    """A wrong option, argument or combination the parser could not catch (exit 2)."""

    exit_code = EXIT_USAGE


class MissingError(BaridError):
    """A store, dataset, tool or credential the command needs is not there (exit 3)."""

    exit_code = EXIT_MISSING


class RefusedError(BaridError):
    """A paid call that was not agreed to, or a request the guard rails refuse (exit 4)."""

    exit_code = EXIT_REFUSED


_CLASS_OF_CODE: Final[dict[int, type[BaridError]]] = {
    EXIT_CHECK_FAILED: CheckFailedError,
    EXIT_USAGE: UsageError,
    EXIT_MISSING: MissingError,
    EXIT_REFUSED: RefusedError,
}


def fail(what: str, why: str, fix: str, *, code: int = EXIT_CHECK_FAILED) -> NoReturn:
    """Print the three lines and exit with ``code``: the one-line way for a command to stop.

    Works the same inside the ``barid`` root command and when a stage's app is run on its own.
    """
    err = _CLASS_OF_CODE.get(code, BaridError)(what, why, fix)
    err.show()
    raise typer.Exit(code)
