"""The hash-chained ledger: the build's chain, ``barid audit verify``, and a tampered copy."""

from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import relate
from typer.testing import CliRunner

from barid.agent.approvals import Approval, Approvals, approval_commands, claim_digest
from barid.agent.audit import GENESIS_HASH, LedgerEvent, Verdict, clone_decisions, event_at, events, verify
from barid.agent.build import record_chain
from barid.agent.cli import app
from barid.agent.commands import apply, parse
from barid.agent.inbox import build_cards, read_cards
from barid.agent.ledger import judgment_id
from barid.agent.session import SessionRecord, load_session
from barid.agent.settings import CAMPUS_STORES, SESSIONS
from barid.catalog import Catalog
from barid.store import clone

FIXTURES = Path(__file__).parent / "fixtures"
CAMPUS = CAMPUS_STORES[1]


@pytest.fixture
def chained(tmp_path: Path, catalog: Catalog) -> Path:
    """A copy of the 2026 campus with its cards rebuilt and its build chain written."""
    if not CAMPUS.exists():
        pytest.skip("campus store not built")
    copy = tmp_path / "campus.rl"
    shutil.copyfile(CAMPUS, copy)
    db = relate.connect(str(copy))
    try:
        build_cards(db, catalog)
        record_chain(db, catalog, approvals=None)
    finally:
        db.close()
    return copy


def _verify(store: Path) -> Verdict:
    db = relate.connect(str(store), read_only=True)
    try:
        return verify(db)
    finally:
        db.close()


def _tamper(store: Path, statement: str) -> None:
    db = relate.connect(str(store))
    try:
        db.execute(statement).consume()
    finally:
        db.close()


def test_an_event_hashes_as_the_parity_fixture_fixes() -> None:
    parity = json.loads((FIXTURES / "hash_parity.json").read_text(encoding="utf-8"))
    after: LedgerEvent | None = None
    for entry in parity["events"]:
        stored = entry["event"]
        event = LedgerEvent.make(
            "QA-DOH",
            after,
            kind=stored["kind"],
            subject=stored["subject"],
            at=stored["at"],
            payload=entry["payload"],
        )
        assert event == LedgerEvent(**stored)
        after = event
    assert parity["genesis_prev_hash"] == GENESIS_HASH


@pytest.mark.parametrize(
    ("value", "text"),
    [
        ("2026-12-03T09:00:00+03:00", "2026-12-03T09:00:00+03:00"),
        ("2026-12-03T06:00:00+00:00", "2026-12-03T06:00:00Z"),
        ("2025-01-05T00:00:00.250+03:00[Asia/Qatar]", "2025-01-05T00:00:00+03:00"),
    ],
)
def test_an_event_time_is_the_text_relate_gives_back(value: str, text: str) -> None:
    assert event_at(value) == text
    db = relate.connect(":memory:")
    assert db.execute("RETURN toString(datetime($t)) AS s", {"t": text}).fetchall()[0]["s"] == text
    with pytest.raises(ValueError, match="offset"):
        event_at("2026-12-03T09:00:00")


def test_the_build_chain_verifies_and_a_rebuild_adds_nothing(chained: Path, catalog: Catalog) -> None:
    db = relate.connect(str(chained))
    try:
        chain = events(db)
        cards = read_cards(db, catalog)
        judgments = db.execute("MATCH (j:Judgment) RETURN count(j) AS n").fetchall()[0]["n"]
        assert chain[0].kind == "genesis" and chain[0].subject == "QA-DOH"
        kinds = [e.kind for e in chain[1:]]
        assert kinds.count("card_created") == len(cards) and kinds.count("judgment_written") == judgments
        written = [e for e in chain if e.kind in {"genesis", "judgment_written", "card_created"}]
        times = [dt.datetime.fromisoformat(e.at.replace("Z", "+00:00")) for e in written]
        assert times == sorted(times), "what the sessions and the inbox wrote is in time order"
        assert record_chain(db, catalog, approvals=None)["LedgerEvent"] == len(chain)
        assert events(db) == chain
    finally:
        db.close()
    verdict = _verify(chained)
    assert verdict.ok and verdict.events == len(chain) and verdict.head == chain[-1]


@pytest.mark.parametrize(
    ("tamper", "first_bad", "problem"),
    [
        (
            "MATCH (e:LedgerEvent {seq: 5}) SET e.payload_json = replace(e.payload_json, ':', ': ')",
            "E-QA-DOH-5",
            "content does not give its hash",
        ),
        (
            "MATCH (e:LedgerEvent {seq: 7}) SET e.at = e.at + duration('PT1S')",
            "E-QA-DOH-7",
            "content does not give its hash",
        ),
        ("MATCH (e:LedgerEvent {seq: 3}) DETACH DELETE e", "E-QA-DOH-4", "missing or repeated"),
        (
            "MATCH (e:LedgerEvent {seq: 2}) SET e.prev_hash = 'sha256:' + substring(e.hash, 7)",
            "E-QA-DOH-2",
            "prev_hash",
        ),
        (
            "MATCH (b:Bundle) SET b.ledger_head = 'sha256:ffff'",
            "E-QA-DOH-",
            "published head",
        ),
    ],
)
def test_a_tampered_copy_fails_naming_the_first_bad_event(
    chained: Path, tamper: str, first_bad: str, problem: str
) -> None:
    _tamper(chained, tamper)
    verdict = _verify(chained)
    assert not verdict.ok and verdict.problem is not None and problem in verdict.problem
    assert verdict.first_bad is not None and verdict.first_bad.startswith(first_bad)


REORDER = """
MATCH (a:LedgerEvent {seq: 3}), (b:LedgerEvent {seq: 4})
WITH a, b, a.id AS first, b.id AS second
SET a.seq = 4, a.id = second, b.seq = 3, b.id = first
"""
"""Swap the places of events 3 and 4, each keeping its content and every hash as written."""


def test_two_events_swapped_in_place_fail_naming_the_first_bad_event(chained: Path) -> None:
    before = {e.hash: e for e in _events(chained)}
    _tamper(chained, REORDER)
    after = _events(chained)
    assert {e.hash for e in after} == set(before), "every hash is left as written"
    assert [after[3].hash, after[4].hash] == [before_at(before, 4), before_at(before, 3)]
    verdict = _verify(chained)
    assert not verdict.ok and verdict.first_bad == "E-QA-DOH-3"
    assert verdict.problem is not None and "prev_hash" in verdict.problem
    bad = CliRunner().invoke(app, ["audit", "verify", str(chained)])
    assert bad.exit_code == 1 and "first bad event E-QA-DOH-3:" in bad.output


def _events(store: Path) -> list[LedgerEvent]:
    db = relate.connect(str(store), read_only=True)
    try:
        return events(db)
    finally:
        db.close()


def before_at(chain: dict[str, LedgerEvent], seq: int) -> str:
    return next(h for h, e in chain.items() if e.seq == seq)


def test_audit_verify_passes_on_the_chain_and_names_the_first_bad_event_on_a_tampered_copy(
    chained: Path,
) -> None:
    runner = CliRunner()
    ok = runner.invoke(app, ["audit", "verify", str(chained)])
    assert ok.exit_code == 0, ok.output
    assert "ok " in ok.output and "events, head E-QA-DOH-" in ok.output
    _tamper(chained, "MATCH (e:LedgerEvent {seq: 1}) SET e.subject = e.subject + 'x'")
    bad = runner.invoke(app, ["audit", "verify", str(chained)])
    assert bad.exit_code == 1 and "first bad event E-QA-DOH-1" in bad.output
    missing = runner.invoke(app, ["audit", "verify", str(chained.with_name("none.rl"))])
    assert missing.exit_code == 3


@pytest.mark.parametrize("store", CAMPUS_STORES, ids=lambda p: p.stem)
def test_the_committed_ledger_verifies(store: Path) -> None:
    if not store.exists():
        pytest.skip("campus store not built")
    verdict = _verify(store)
    assert verdict.ok, f"{verdict.first_bad}: {verdict.problem}"


def test_an_applied_approval_becomes_an_approve_command_in_the_chain(
    chained: Path, tmp_path: Path, catalog: Catalog
) -> None:
    db = relate.connect(str(chained))
    try:

        def session_of(card: dict[str, Any]) -> SessionRecord:
            rows = db.execute("MATCH (j:Judgment {id: $j}) RETURN j.session AS s", {"j": card["judgment"]})
            return load_session(SESSIONS / f"{rows.fetchall()[0]['s']}.json")

        # A card a judgment as of the end-2025 snapshot explains: approved on 3 January 2026, after it.
        card = next(
            c for c in read_cards(db, catalog) if c["judgment"] and str(session_of(c).as_of) <= "2026-01-03"
        )
        record = session_of(card)
        index, finding = next(
            (i, f)
            for i, f in enumerate(record.diagnosis.findings)
            if judgment_id(record.id, i, f.claim) == card["judgment"]
        )
        approval = Approval(
            session=record.id,
            finding=index + 1,
            claim=claim_digest(finding.claim),
            work_order=card["work_order"],
            by="facility-manager",
            applied_on="2026-01-04",  # type: ignore[arg-type]
            approved_at="2026-01-03T09:00:00+03:00",  # type: ignore[arg-type]
        )
        plan = Approvals(graded_at="2026-11-01T09:00:00+03:00", approvals=[approval])  # type: ignore[arg-type]
        assert approval_commands(db, plan, {record.id: record}) == [], "not approved in this store"
        db.execute(
            "MATCH (j:Judgment {id: $j}) SET j.approved_at = datetime()", {"j": card["judgment"]}
        ).consume()
        [command] = [c for c in approval_commands(db, plan, {record.id: record}) if c.target == card["id"]]
        assert (command.kind, command.role, command.work_order) == (
            "approve",
            "facility-manager",
            card["work_order"],
        )
        path = tmp_path / "approvals.yaml"
        path.write_text(json.dumps(plan.model_dump(mode="json")), encoding="utf-8")
        counts = record_chain(db, catalog, approvals=path)
        assert counts["Decision"] >= 1
        decided = [e for e in events(db) if e.kind == "decided"]
        assert f"D-{command.id}" in {e.subject for e in decided}
        assert db.execute("MATCH (c:InboxItem {id: $c}) RETURN c.state AS s", {"c": card["id"]}).fetchall()[
            0
        ]["s"] in {
            "approved",
            "verified",
        }
    finally:
        db.close()
    assert _verify(chained).ok


def test_the_inbox_commands_preview_on_a_bundle_and_apply_to_a_folder_store(
    chained: Path, tmp_path: Path
) -> None:
    runner = CliRunner()
    db = relate.connect(str(chained), read_only=True)
    try:
        card = read_cards(db, Catalog.load(Path(__file__).resolve().parents[2] / "queries"))[0]
    finally:
        db.close()
    approve = ["inbox", "approve", card["id"], "--at", "2026-12-03T09:00:00+03:00", "--id", "cli-1"]
    shown = runner.invoke(app, [*approve, "--store", str(chained), "--preview"])
    assert shown.exit_code == 0, shown.output
    assert "moves from new to approved" in shown.output and "+ Decision D-cli-1" in shown.output
    refused = runner.invoke(app, [*approve, "--store", str(chained)])
    assert refused.exit_code != 0, "a committed bundle is never written"
    folder = clone(chained, tmp_path / "work")
    applied = runner.invoke(app, [*approve, "--store", str(folder)])
    assert applied.exit_code == 0 and "applied; ledger E-QA-DOH-" in applied.output, applied.output
    again = runner.invoke(
        app, ["inbox", "dismiss", card["id"], "--store", str(folder), "--reason-code", "bored"]
    )
    assert again.exit_code == 1 and "was not applied" in again.output
    assert _verify(folder).ok


def _clone(store: Path, root: Path) -> tuple[bytes, Verdict]:
    folder = clone_decisions(store, root)
    db = relate.connect(str(folder), read_only=True)
    try:
        return (folder / "graph.json").read_bytes(), verify(db)
    finally:
        db.close()


def test_the_decisions_clone_is_stable_verifies_and_shows_a_decision(
    chained: Path, catalog: Catalog, tmp_path: Path
) -> None:
    before, verdict = _clone(chained, tmp_path / "a")
    assert verdict.ok and verdict.events > 1, "the clone carries the whole chain, and it verifies"
    assert _clone(chained, tmp_path / "b")[0] == before, "the same decisions give the same bytes"

    db = relate.connect(str(chained))
    try:
        card = read_cards(db, catalog)[0]["id"]
        approve = {"id": "clone-1", "kind": "approve", "target": card, "role": "facility-manager"}
        apply(db, catalog, parse(approve | {"at": "2026-12-03T09:00:00+03:00"}))
    finally:
        db.close()
    after, verdict = _clone(chained, tmp_path / "a")
    assert verdict.ok and after != before and b'"D-clone-1"' in after

    db = relate.connect(str(chained))
    try:
        apply(db, catalog, parse(approve | {"at": "2026-12-03T09:00:00+03:00"}))
    finally:
        db.close()
    assert _clone(chained, tmp_path / "a")[0] == after, "a replayed command leaves the clone unchanged"
