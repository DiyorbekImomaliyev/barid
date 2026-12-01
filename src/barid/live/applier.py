"""The command queue and its consumer: a person's commands, applied in order, each exactly once.

The live store has one writer, the live run. A command that arrives while it runs (``barid live
command`` finding the store locked, or a message on ``barid/v1/<site>/commands``) is written to
``commands/pending/`` as one JSON file, named by the time it was queued, and the run applies
the queue in that order between windows.

Applying goes through :func:`barid.agent.commands.apply` and nothing else, so the live path
writes a ``Decision`` or a note exactly as the CLI and the browser do, ledger event included.
A file is moved to ``applied/`` once its command is in the ledger, or to ``refused/`` with the
reason. A command the ledger already holds (a crash after applying it, before moving its file;
the same file queued twice) is not applied again: :func:`barid.agent.commands.recorded`.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import relate

from barid.agent import commands
from barid.catalog import Catalog
from barid.ingest.segments import durable_write
from barid.obs import log

__all__ = ["Applier", "CommandQueue", "Settled"]

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")


@dataclass(frozen=True, slots=True)
class Settled:
    file: str
    command: str | None
    verdict: Literal["applied", "already", "refused"]
    reason: str | None = None


class CommandQueue:
    """``pending/`` in arrival order, then ``applied/`` or ``refused/``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.pending_dir = root / "pending"
        self.applied_dir = root / "applied"
        self.refused_dir = root / "refused"

    def enqueue(self, command: Mapping[str, Any]) -> Path:
        """Queue one command durably; files sort in the order they were queued."""
        name = f"{time.time_ns():020d}-{_UNSAFE.sub('_', str(command.get('id', 'command')))[:64]}.json"
        data = json.dumps(dict(command), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        return durable_write(self.pending_dir / name, data.encode())

    def pending(self) -> list[Path]:
        for tmp in self.pending_dir.glob("*.tmp") if self.pending_dir.is_dir() else []:
            tmp.unlink()
        return sorted(self.pending_dir.glob("*.json")) if self.pending_dir.is_dir() else []

    def settle(self, path: Path, settled: Settled) -> None:
        if settled.verdict == "refused":
            body = {
                "command": json.loads(path.read_text()) if _is_json(path) else None,
                "reason": settled.reason,
            }
            durable_write(
                self.refused_dir / path.name, (json.dumps(body, indent=2, sort_keys=True) + "\n").encode()
            )
            path.unlink()
            return
        self.applied_dir.mkdir(parents=True, exist_ok=True)
        path.replace(self.applied_dir / path.name)

    def count(self, verdict: Literal["applied", "refused"]) -> int:
        folder = self.applied_dir if verdict == "applied" else self.refused_dir
        return len(list(folder.glob("*.json"))) if folder.is_dir() else 0


def _is_json(path: Path) -> bool:
    try:
        json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    return True


class Applier:
    """Applies the queue in order through :mod:`barid.agent.commands`, and only through it."""

    def __init__(self, db: relate.Connection, catalog: Catalog, queue: CommandQueue) -> None:
        self._db, self._catalog, self.queue = db, catalog, queue
        self.last_command: str | None = None

    def drain(self) -> list[Settled]:
        done: list[Settled] = []
        for path in self.queue.pending():
            settled = self._one(path)
            self.queue.settle(path, settled)
            log(
                "command." + settled.verdict,
                level="warning" if settled.verdict == "refused" else "info",
                command=settled.command,
                file=settled.file,
                reason=settled.reason,
            )
            if settled.verdict != "refused":
                self.last_command = settled.command
            done.append(settled)
        return done

    def _one(self, path: Path) -> Settled:
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError) as exc:
            return Settled(path.name, None, "refused", f"not a JSON command: {exc}")
        if not isinstance(data, dict):
            return Settled(path.name, None, "refused", "not a JSON object")
        payload: dict[str, Any] = data  # pyright: ignore[reportUnknownVariableType]
        try:
            command = commands.parse(payload)
        except commands.CommandError as exc:
            return Settled(path.name, str(payload.get("id")), "refused", str(exc))
        if commands.recorded(self._db, command):
            return Settled(path.name, command.id, "already", "the ledger already records this command")
        try:
            commands.apply(self._db, self._catalog, command)
        except commands.CommandError as exc:
            return Settled(path.name, command.id, "refused", str(exc))
        return Settled(path.name, command.id, "applied")
