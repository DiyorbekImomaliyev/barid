"""``sessions.json``: the recorded answers a browser bundle replays, with no model in the browser.

A recording (:mod:`barid.agent.session`) holds the question, the model's report, the Diagnosis the
harness made of it and every tool call in order: what the model asked for, what the guard decided
and the digest of what came back. A store carries the judgments of the packaged sessions that
verified when it was built (:mod:`barid.agent.build`), each with its session's id, so a bundle
ships exactly those sessions: an answer whose judgments are not in the graph is not offered beside
it. Only answers to a question ship; the ambient workflow's card calls have none.

Each record is checked before it goes out, since the file is served to anyone who opens the
explorer: it must load as a :class:`~barid.agent.session.SessionRecord` (format 1 or 2) and hold
no absolute path, e-mail address or API key. It ships as saved, beside the ids the ledger gives
its Diagnosis's findings, in order, so the browser finds each finding's inbox card by its judgment::

    {"format": "barid-sessions/1",
     "sessions": [{"judgments": ["J-…", …], "record": {…the record as saved…}}, …]}

Newest recording first. A store with no recorded answers ships an empty list, which the browser
reads as "none recorded here yet".
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import relate

from barid.agent.ledger import judgment_id
from barid.agent.session import SessionRecord, load_session
from barid.export.wire import ExportError
from barid.schema import Label

__all__ = ["FILENAME", "FORMAT", "sessions_json", "shareable_problems"]

FORMAT = "barid-sessions/1"
"""Bumped when the browser must read ``sessions.json`` differently; a record's own format is its own."""
FILENAME = "sessions.json"
CARD_CALLS = "cards"
"""Where, under the sessions folder, the ambient workflow's recorded card calls live."""

_SESSIONS_IN_STORE = (
    f"MATCH (j:`{Label.JUDGMENT}`) WHERE j.session IS NOT NULL "
    "RETURN DISTINCT j.session AS session ORDER BY session LIMIT 1000"
)

_PROBLEMS = (
    (
        "an absolute path",
        re.compile(
            r"(?:^|[\s\"'(=,:\[])(?:/(?:Users|home|root|private|tmp|var|opt|mnt|Volumes)/|[A-Za-z]:\\|~/|file://)"
        ),
    ),
    ("an e-mail address", re.compile(r"[\w.%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")),
    ("an API key", re.compile(r"sk-ant-|ANTHROPIC_API_KEY")),
)


def _strings(value: Any, where: str) -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield where, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(str(key), f"{where} key")
            yield from _strings(item, f"{where}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings(item, f"{where}[{index}]")


def shareable_problems(record: dict[str, Any]) -> list[str]:
    """Where a record, as JSON, holds something a reader of the public bundle should not see."""
    return [
        f"{where} holds {what}"
        for where, text in _strings(record, "record")
        for what, pattern in _PROBLEMS
        if pattern.search(text)
    ]


def _packaged(folder: Path) -> dict[str, Path]:
    paths = [*sorted(folder.glob("*.json")), *sorted((folder / CARD_CALLS).glob("*.json"))]
    return {path.stem: path for path in paths}


def sessions_json(db: relate.Connection, folder: Path | None) -> bytes:
    """The recorded answers whose judgments ``db`` (only read) holds, from ``folder``, checked."""
    named = [str(r["session"]) for r in db.execute(_SESSIONS_IN_STORE).fetchall()]
    packaged = _packaged(folder) if folder is not None and folder.is_dir() else {}
    records: list[SessionRecord] = []
    for session in named:
        path = packaged.get(session)
        # A store built elsewhere may cite sessions this package does not hold: nothing to replay.
        if path is None:
            continue
        try:
            record = load_session(path)
        except ValueError as err:
            msg = f"recorded session {path.name} does not load: {err}"
            raise ExportError(msg) from err
        if record.question_id is not None:
            records.append(record)
    shipped: list[dict[str, Any]] = []
    for record in sorted(records, key=lambda r: (r.created_at, r.id), reverse=True):
        data = record.model_dump(mode="json")
        if problems := shareable_problems(data):
            msg = f"recorded session {record.id} cannot ship in a public bundle: {'; '.join(problems)}"
            raise ExportError(msg)
        judgments = [judgment_id(record.id, i, f.claim) for i, f in enumerate(record.diagnosis.findings)]
        shipped.append({"judgments": judgments, "record": data})
    text = json.dumps(
        {"format": FORMAT, "sessions": shipped}, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return (text + "\n").encode()
