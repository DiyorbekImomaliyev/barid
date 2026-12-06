"""Machine-readable output: the one way every ``--json`` flag prints.

Keys are stable: a command's documented keys (``docs/cli.md``) are only ever added to. The
document is pretty-printed with two-space indents and the keys in the order the command gives.
"""

from __future__ import annotations

import json
from typing import Annotated, Any

import typer

__all__ = ["JsonOption", "emit_json"]

JsonOption = Annotated[
    bool, typer.Option("--json", help="Print the result as JSON (keys in docs/cli.md) instead of a table.")
]
"""The option every table-printing command carries."""


def emit_json(payload: Any) -> None:
    """Print ``payload`` as JSON on standard output."""
    typer.echo(json.dumps(payload, indent=2, default=str))
