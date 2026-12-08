"""The inbox the campus stores ship: the build's last hook writes one card per finding.

The committed bundles are read only; a test that writes works on a copy. The cards the 2026
campus ships are the cards the contract fixture records, every card meets the JSON Schema, and
running the hook again, on the built store or on the same graph without its cards, writes the
same cards.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate
from jsonschema import Draft202012Validator

from barid.agent.build import write_inbox_cards, write_search_entries
from barid.agent.inbox import read_cards
from barid.agent.settings import QUERIES
from barid.catalog import Catalog
from barid.paths import BuildContext

REPO = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / "fixtures" / "inbox_campus.json"
CARD_SCHEMA = Draft202012Validator(
    json.loads((REPO / "queries" / "contract" / "inbox_card.schema.json").read_text(encoding="utf-8"))
)
CAMPUS_STORES = ("qa-doh-campus-2025", "qa-doh-campus")

_CARDS = """
MATCH (c:InboxItem)
RETURN c.id AS id, properties(c) AS card,
       COLLECT { MATCH (c)-[r]->(x) RETURN type(r) + ' ' + x.id AS hop ORDER BY hop } AS out
ORDER BY id
"""
_NODES = "MATCH (n) RETURN count(n) AS n"
_RELS = "MATCH ()-[r]->() WHERE type(r) <> 'PREVIEWS' RETURN count(r) AS n"
"""The twin's previews link to the cards in a later hook (:mod:`barid.live.whatif`), so a card
written afresh has none yet; they are not the inbox hook's to write."""


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return Catalog.load(QUERIES)


def _bundle(store_id: str) -> Path:
    path = REPO / "stores" / f"{store_id}.rl"
    if not path.exists():
        pytest.skip(f"{store_id} not built")
    return path


@pytest.fixture(params=CAMPUS_STORES)
def shipped(request: pytest.FixtureRequest) -> Iterator[relate.Connection]:
    """A committed campus bundle, read only."""
    db = relate.connect(str(_bundle(request.param)), read_only=True)
    yield db
    db.close()


def _json(value: object) -> Any:
    return json.loads(json.dumps(value))


def _state(db: relate.Connection) -> tuple[list[dict[str, Any]], int, int]:
    """Every card with its outgoing hops, and the size of the graph."""
    cards = [dict(r) for r in db.execute(_CARDS).fetchall()]
    return cards, db.execute(_NODES).fetchall()[0]["n"], db.execute(_RELS).fetchall()[0]["n"]


def _rerun(store_id: str, tmp_path: Path, *, strip: bool) -> tuple[list[dict[str, Any]], int, int]:
    """Copy the bundle, optionally leave it as the inbox hook meets it in a fresh build (no cards, no
    chain, none of the people's decisions and notes the chain applies), run the hook and the one the
    build runs after it (the search entries, which describe the cards), and return what they leave."""
    work = tmp_path / f"{store_id}.rl"
    shutil.copyfile(_bundle(store_id), work)
    if strip:
        db = relate.connect(str(work))
        for label in ("InboxItem", "LedgerEvent", "Decision", "Feedback"):
            db.execute(f"MATCH (n:{label}) DETACH DELETE n").consume()
        db.close()
    ctx = BuildContext(store_id=store_id, root=REPO, work_dir=work, data_dir=tmp_path)
    write_inbox_cards(ctx)
    write_search_entries(ctx)
    db = relate.connect(str(work), read_only=True)
    try:
        return _state(db)
    finally:
        db.close()


def test_the_campus_ships_the_fixture_cards(catalog: Catalog) -> None:
    db = relate.connect(str(_bundle("qa-doh-campus")), read_only=True)
    try:
        cards = _json(read_cards(db, catalog))
    finally:
        db.close()
    expected = json.loads(FIXTURE.read_text(encoding="utf-8"))["cards"]
    assert [c["id"] for c in cards] == [c["id"] for c in expected]
    assert cards == expected


def test_every_shipped_card_meets_the_schema(shipped: relate.Connection, catalog: Catalog) -> None:
    cards = _json(read_cards(shipped, catalog))
    assert cards, "a campus store ships its inbox"
    for card in cards:
        errors = [f"{list(e.absolute_path)}: {e.message}" for e in CARD_SCHEMA.iter_errors(card)]
        assert not errors, f"{card['id']}: {errors[:5]}"


def test_a_shipped_card_is_never_stored_as_measured(shipped: relate.Connection) -> None:
    rows = shipped.execute(
        "MATCH (c:InboxItem) RETURN c.id AS id, c.value_basis AS basis, c.simulated AS simulated"
    ).fetchall()
    assert rows and all(r["basis"] in {"estimate", "none"} for r in rows)
    assert all(r["simulated"] is True for r in rows), "the campus is simulated, and every card says so"


@pytest.mark.parametrize("store_id", CAMPUS_STORES)
def test_running_the_hook_again_changes_nothing(store_id: str, tmp_path: Path) -> None:
    db = relate.connect(str(_bundle(store_id)), read_only=True)
    try:
        before = _state(db)
    finally:
        db.close()
    assert _rerun(store_id, tmp_path, strip=False) == before


@pytest.mark.parametrize("store_id", CAMPUS_STORES)
def test_a_fresh_build_writes_the_same_cards(store_id: str, tmp_path: Path) -> None:
    db = relate.connect(str(_bundle(store_id)), read_only=True)
    try:
        before = _state(db)
    finally:
        db.close()
    assert _rerun(store_id, tmp_path, strip=True) == before
