"""The recorded answers a bundle ships: the sessions whose judgments its store carries, checked for what a
public file must not hold."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate

from barid.agent.ledger import judgment_id
from barid.agent.session import SessionRecord, load_session
from barid.agent.settings import SESSIONS
from barid.export.sessions import FORMAT, sessions_json, shareable_problems
from barid.export.wire import ExportError
from barid.store import open_store

_ROOT = Path(__file__).resolve().parents[2]
_CAMPUS = _ROOT / "stores" / "qa-doh-campus.rl"
_HOTEL = _ROOT / "stores" / "qa-doh-hotel.rl"


@pytest.fixture
def db() -> Iterator[relate.Connection]:
    conn = relate.connect(":memory:")
    yield conn
    conn.close()


def _judge(db: relate.Connection, *sessions: str) -> None:
    for n, session in enumerate(sessions):
        db.execute(
            "CREATE (:Judgment {id: $id, session: $session})", {"id": f"J-{n}", "session": session}
        ).consume()


def _record(**changes: Any) -> SessionRecord:
    return load_session(SESSIONS / "s5.json").model_copy(update=changes)


def _save(folder: Path, record: SessionRecord) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{record.id}.json").write_text(record.model_dump_json(indent=1) + "\n", "utf-8")


def _shipped(data: bytes) -> list[dict[str, Any]]:
    payload = json.loads(data)
    assert payload["format"] == FORMAT
    return payload["sessions"]


def test_ships_the_answers_whose_judgments_the_store_carries_newest_first(
    db: relate.Connection, tmp_path: Path
) -> None:
    folder = tmp_path / "sessions"
    _save(folder, _record(id="older", created_at="2026-11-25T14:00:00+00:00"))
    _save(folder, _record(id="newer", created_at="2026-11-25T15:00:00+00:00"))
    _save(folder, _record(id="unjudged"))
    _judge(db, "older", "newer", "newer", "not-packaged")

    shipped = _shipped(sessions_json(db, folder))

    assert [s["record"]["id"] for s in shipped] == ["newer", "older"]
    first = shipped[0]
    record = SessionRecord.model_validate(first["record"])
    assert first["judgments"] == [
        judgment_id("newer", i, f.claim) for i, f in enumerate(record.diagnosis.findings)
    ]
    assert first["record"] == json.loads(
        _record(id="newer", created_at="2026-11-25T15:00:00+00:00").model_dump_json()
    )


def test_a_card_call_is_not_an_answer(db: relate.Connection, tmp_path: Path) -> None:
    folder = tmp_path / "sessions"
    _save(folder / "cards", _record(id="card-0123456789ab", question_id=None))
    _judge(db, "card-0123456789ab")
    assert _shipped(sessions_json(db, folder)) == []


def test_a_store_with_no_judgments_ships_an_empty_list(db: relate.Connection) -> None:
    assert _shipped(sessions_json(db, SESSIONS)) == []
    assert _shipped(sessions_json(db, None)) == []


@pytest.mark.parametrize(
    ("text", "what"),
    [
        ("read /Users/someone/stores/x.rl", "an absolute path"),
        ("C:\\stores\\x.rl", "an absolute path"),
        ("see ~/notes", "an absolute path"),
        ("ask facilities@example.org", "an e-mail address"),
        ("key sk-ant-abc", "an API key"),
    ],
)
def test_a_record_that_leaks_does_not_ship(
    db: relate.Connection, tmp_path: Path, text: str, what: str
) -> None:
    folder = tmp_path / "sessions"
    record = _record(id="leaky")
    record.tool_calls[0].input = {"note": text}
    _save(folder, record)
    _judge(db, "leaky")
    with pytest.raises(ExportError, match=rf"leaky cannot ship.*tool_calls\[0\]\.input\.note holds {what}"):
        sessions_json(db, folder)


def test_ordinary_words_are_not_problems() -> None:
    clean = {
        "statement": "MATCH (n) // a comment\nRETURN n",
        "unit": "kWh/m2",
        "day": "2025-12-31",
        "ratio": "3/4",
    }
    assert shareable_problems(clean) == []


def test_every_packaged_session_is_shareable() -> None:
    for path in sorted(SESSIONS.glob("*.json")):
        assert shareable_problems(json.loads(path.read_text("utf-8"))) == [], path.name


@pytest.mark.skipif(not _CAMPUS.exists() or not _HOTEL.exists(), reason="campus or hotel store not built")
def test_each_site_ships_the_recorded_answers_its_store_holds() -> None:
    """Each bundle ships the sessions whose judgments its store holds: the campus's and the hotel's,
    never the other site's."""
    held = "MATCH (j:Judgment) RETURN collect(DISTINCT j.session) AS ids"
    shipped: dict[str, list[str]] = {}
    for name, path in (("campus", _CAMPUS), ("hotel", _HOTEL)):
        db = open_store(path, read_only=True)
        try:
            shipped[name] = [s["record"]["id"] for s in _shipped(sessions_json(db, SESSIONS))]
            judged = sorted(str(i) for i in db.execute(held).fetchall()[0]["ids"])
        finally:
            db.close()
        assert sorted(shipped[name]) == judged and judged, name
    assert not set(shipped["campus"]) & set(shipped["hotel"])
    assert "flagship" in shipped["campus"] and "h2" in shipped["hotel"]
