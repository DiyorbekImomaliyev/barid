"""Notices: a card that needs a person reaches the facility team once, safely, and never stalls ingest.

Every receiver is on this machine (``_receiver``). The tiny twin's night posts one card that needs
you, ``SCENE_CARD``; its notice goes to the notices file always, and to the webhook when one is set.
"""

from __future__ import annotations

import dataclasses
import json
import socket
from pathlib import Path
from typing import Any

import pytest
from _receiver import Receiver
from _twin import (
    FAST,
    LIVE,
    SCENE_CARD,
    SITE,
    facts,
    feed,
    fingerprint,
    local,
    notices_file,
    payload,
    run,
    write_replay,
)
from typer.testing import CliRunner

import barid.live.rules as live_rules
from barid.agent import commands
from barid.agent.settings import QUERIES
from barid.catalog import Catalog
from barid.cli import app
from barid.errors import RefusedError
from barid.live.notices import FILE, NOTIFY_SECRET_ENV, NOTIFY_WEBHOOK_ENV, Webhook, sign, webhook
from barid.live.service import LiveOptions
from barid.live.workspace import Workspace
from barid.store import open_store

NOTICE = f"N-{SCENE_CARD}"
SECRET = b"a shared secret the receiver also holds"
KEYS = {
    "v", "kind", "id", "card", "site", "title", "where", "since", "posted",
    "kwh", "kwh_basis", "kwh_period", "kwh_note", "simulated", "link", "text",
}  # fmt: skip
"""A notice says this much and no more: no readings, no guest data, no ids of people."""
PLAIN_HTTP = "plain http may only reach this machine; anything else needs https"


def options(url: str, **tuning: Any) -> LiveOptions:
    """FAST with a webhook to ``url``, retried quickly so a test does not wait on backoff."""
    hook = webhook(url, secret=SECRET.decode(), **({"backoff_s": 0.01, "drain_s": 5.0} | tuning))
    return dataclasses.replace(FAST, webhook=hook)


def notices(space: Workspace) -> dict[str, dict[str, Any]]:
    """Each notice node by id, with every property the graph keeps for it."""
    db = open_store(space.store, read_only=True)
    try:
        rows = db.execute(
            "MATCH (n:Notice)-[:NOTICE_OF]->(c:InboxItem) "
            "RETURN n.id AS id, c.id AS card, n.channel AS channel, n.state AS state, "
            "n.receiver AS receiver, n.attempts AS attempts, n.error AS error, "
            "toString(n.posted_at) AS posted_at, toString(n.sent_at) AS sent_at, n.body_json AS body "
            "ORDER BY id"
        ).fetchall()
    finally:
        db.close()
    return {str(r["id"]): dict(r) for r in rows}


def file_lines(space: Workspace) -> list[bytes]:
    return (space.notices / FILE).read_bytes().splitlines()


def without_notices(found: dict[str, Any]) -> dict[str, Any]:
    """A fingerprint less the graph's notices: what a run leaves whatever its webhook did."""
    return {k: v for k, v in found.items() if k != "notices"}


def test_a_card_that_needs_you_is_noticed_once_and_never_again_on_a_restart(
    space: Workspace, tmp_path: Path
) -> None:
    replay = write_replay(tmp_path / "feed.jsonl", feed())
    summary = run(space, replay)
    assert [n.card for n in summary.notices] == [SCENE_CARD]
    (line,) = file_lines(space)
    notice = json.loads(line)
    assert set(notice) == KEYS
    assert notice["id"] == NOTICE and notice["card"] == SCENE_CARD and notice["site"] == SITE
    assert notice["link"] == f"#/today?card={SCENE_CARD}"
    assert notice["since"] == "2026-01-09T01:00:00+03:00", "the time the fault began, in the site's zone"
    assert (notice["kwh"], notice["kwh_basis"]) == (None, "none") and notice["kwh_note"], "as the card says"
    assert notice["text"] == (
        f"Needs you: {notice['title']}, since Fri 9 Jan 01:00. No kWh estimate yet. Open {notice['link']}"
    )
    (node,) = notices(space).values()
    assert (node["card"], node["channel"], node["state"]) == (SCENE_CARD, "file", "sent")
    assert node["receiver"] == FILE
    assert node["body"].encode() == line, "the graph keeps the notice word for word"
    assert node["posted_at"].startswith("2026-01-09T"), "the twin's clock when it posted the card"

    again = run(space, replay)  # resumes at the end of the same file
    after = run(space, write_replay(tmp_path / "quiet.jsonl", []))
    assert again.notices == [] and after.notices == []
    assert file_lines(space) == [line] and len(notices(space)) == 1


def test_the_webhook_gets_the_notice_once_signed_and_the_graph_names_only_its_origin(
    space: Workspace, tmp_path: Path
) -> None:
    replay = write_replay(tmp_path / "feed.jsonl", feed())
    with Receiver() as receiver:
        summary = run(space, replay, options=options(receiver.url))
        run(space, write_replay(tmp_path / "quiet.jsonl", []), options=options(receiver.url))
    assert [n.channels for n in summary.notices] == [(("file", "sent"), ("webhook", "sent"))]
    (got,) = receiver.received
    assert got.path == "/hooks/T0/B0/token-in-the-path"
    assert got.headers["content-type"].startswith("application/json")
    assert got.headers["x-barid-notice"] == NOTICE
    assert got.headers["x-barid-signature-256"] == sign(SECRET, got.body)
    assert got.body == file_lines(space)[0], "the webhook and the file carry the same bytes"
    assert json.loads(got.body)["text"].startswith("Needs you: ")
    hooked = notices(space)[f"{NOTICE}-webhook"]
    assert (hooked["state"], hooked["attempts"], hooked["error"]) == ("sent", 1, None)
    assert hooked["sent_at"] is not None
    assert hooked["receiver"] == receiver.url.split("/hooks", 1)[0], "never the path, which holds a token"
    assert "token" not in json.dumps(facts(space, "notices"))


def test_a_receiver_that_fails_is_retried_then_recorded_failed_and_ingest_ends_as_without_it(
    space: Workspace, tmp_path: Path, reference: dict[str, Any]
) -> None:
    replay = write_replay(tmp_path / "feed.jsonl", feed())
    with Receiver(answers=[500]) as receiver:
        summary = run(space, replay, options=options(receiver.url, attempts=3))
    assert len(receiver.received) == 3, "three attempts, then it gives up"
    hooked = notices(space)[f"{NOTICE}-webhook"]
    assert (hooked["state"], hooked["attempts"], hooked["error"]) == ("failed", 3, "HTTP 500")
    assert fingerprint(space, leave_out=("notices",)) == without_notices(reference)
    assert summary.derived_to == summary.watermark, "every window was derived"
    shown = CliRunner().invoke(app, ["live", "status", "--work", str(space.root)], catch_exceptions=False)
    counts = "file: 1 sent, 0 failed, 0 pending; webhook: 0 sent, 1 failed, 0 pending"
    assert f"notices    {counts}" in shown.output


@pytest.mark.parametrize(
    ("answer", "error"), [(404, "HTTP 404"), (302, "HTTP 302: redirects are not followed")]
)
def test_an_answer_another_try_cannot_fix_fails_at_once(
    space: Workspace, tmp_path: Path, answer: int, error: str
) -> None:
    with Receiver(answers=[answer]) as receiver:
        run(space, write_replay(tmp_path / "feed.jsonl", feed()), options=options(receiver.url))
    assert len(receiver.received) == 1, "a wrong address or a redirect is not retried, and never followed"
    hooked = notices(space)[f"{NOTICE}-webhook"]
    assert (hooked["state"], hooked["attempts"], hooked["error"]) == ("failed", 1, error)


def test_a_receiver_that_never_answers_does_not_hold_ingest_and_the_next_run_sends_the_notice(
    space: Workspace, tmp_path: Path, reference: dict[str, Any]
) -> None:
    replay = write_replay(tmp_path / "feed.jsonl", feed())
    with Receiver(hang=True) as stuck:
        summary = run(space, replay, options=options(stuck.url, timeout_s=60.0, drain_s=0.2))
        assert len(stuck.received) == 1, "the notice went out and was never answered"
    assert summary.wall_s < 40, "ingest did not wait a minute for the receiver"
    (card,) = summary.cards
    assert card.latency_s is not None and card.latency_s < 30
    assert notices(space)[f"{NOTICE}-webhook"]["state"] == "pending"
    assert fingerprint(space, leave_out=("notices",)) == without_notices(reference)
    with Receiver() as healthy:
        run(space, write_replay(tmp_path / "quiet.jsonl", []), options=options(healthy.url))
        run(space, write_replay(tmp_path / "still.jsonl", []), options=options(healthy.url))
    assert len(healthy.received) == 1, "the pending notice is sent by the next run, once"
    assert healthy.received[0].headers["x-barid-notice"] == NOTICE
    assert notices(space)[f"{NOTICE}-webhook"]["state"] == "sent"


def test_a_crash_after_the_notice_is_recorded_sends_it_once(
    space: Workspace, tmp_path: Path, reference: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The derive dies after the notices are recorded and before the ledger records the card."""

    class CrashError(Exception):
        pass

    def crash(*_: Any, **__: Any) -> None:
        raise CrashError

    replay = write_replay(tmp_path / "feed.jsonl", feed())
    with Receiver() as receiver:
        monkeypatch.setattr(live_rules, "record_chain", crash)
        with pytest.raises(CrashError):
            run(space, replay, options=options(receiver.url))
        monkeypatch.undo()
        assert receiver.received == [], "nothing is sent before the derive commits"
        assert notices(space)[f"{NOTICE}-webhook"]["state"] == "pending"
        run(space, replay, options=options(receiver.url))
    assert len(receiver.received) == 1
    assert notices_file(space) == [NOTICE]
    assert fingerprint(space)["notices"] == [
        {"id": f"{NOTICE}-file", "card": SCENE_CARD, "channel": "file", "state": "sent"},
        {"id": f"{NOTICE}-webhook", "card": SCENE_CARD, "channel": "webhook", "state": "sent"},
    ]
    assert fingerprint(space, leave_out=("notices",)) == without_notices(reference)


def test_a_card_memory_keeps_quiet_is_not_noticed(space: Workspace, tmp_path: Path) -> None:
    """A site-wide note says to expect anything this week; the weekend card then waits, unsent."""
    ghost = payload("ghost", local("2026-01-08T01:00"), 1000, value=1.0)
    first = [m for m in feed() if m["ts"] < "2026-01-09"]
    run(space, write_replay(tmp_path / "thursday.jsonl", [*first[:10], ghost, *first[10:]]))
    (ghost_card,) = [c for c in facts(space, "cards") if "stream_unknown" in c["id"]]
    assert notices_file(space) == [f"N-{ghost_card['id']}"]
    note = {
        "id": "expect-commissioning",
        "kind": "expect",
        "target": ghost_card["id"],
        "role": "facility-manager",
        "at": "2026-01-08T23:00:00+03:00",
        "reason": "Commissioning all week: units run at odd hours on purpose.",
        "scope": "site",
        "valid_to": "2026-01-15T00:00:00+03:00",
    }
    db = open_store(space.store, schema=False)
    try:
        commands.apply(db, Catalog.load(QUERIES), commands.parse(note))
    finally:
        db.close()
    rest = [m for m in feed() if m["ts"] >= "2026-01-09"]
    summary = run(space, write_replay(tmp_path / "friday.jsonl", rest))
    assert SCENE_CARD in {c.card for c in summary.cards}
    db = open_store(space.store, read_only=True)
    try:
        query = "MATCH (c:InboxItem {id: $id}) RETURN c.state AS state"
        (scene,) = db.execute(query, {"id": SCENE_CARD}).fetchall()
    finally:
        db.close()
    assert scene["state"] == "suppressed", "memory keeps the weekend card quiet"
    assert summary.notices == [] and NOTICE not in notices_file(space)
    assert all(n["card"] != SCENE_CARD for n in notices(space).values())


def test_a_line_a_crash_cut_short_is_dropped_and_the_notice_written_whole(
    space: Workspace, tmp_path: Path
) -> None:
    (space.notices).mkdir(parents=True)
    (space.notices / FILE).write_bytes(b'{"id":"N-cut-short","te')
    run(space, write_replay(tmp_path / "feed.jsonl", feed()))
    assert notices_file(space) == [NOTICE]


def test_without_a_webhook_a_run_opens_no_connection(
    space: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_: Any, **__: Any) -> None:
        msg = "no connection may be opened"
        raise AssertionError(msg)

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    summary = run(space, write_replay(tmp_path / "feed.jsonl", feed()))
    assert [n.channels for n in summary.notices] == [(("file", "sent"),)]


@pytest.mark.parametrize(
    "url",
    [
        "https://hooks.example.com/services/T0/B0/x",
        "http://127.0.0.1:8787/notices",
        "http://localhost:8787/",
        "http://[::1]:8787/",
    ],
)
def test_https_or_this_machine_is_accepted(url: str) -> None:
    hook = webhook(url)
    assert isinstance(hook, Webhook) and hook.url == url and hook.secret is None
    assert "/services" not in hook.receiver and "/notices" not in hook.receiver


@pytest.mark.parametrize(
    ("url", "why"),
    [
        ("http://hooks.example.com/services/T0/B0/x", PLAIN_HTTP),
        ("http://10.0.0.5:8080/notices", PLAIN_HTTP),
        ("http://127.0.0.1.example.com/", PLAIN_HTTP),
        ("ftp://hooks.example.com/notices", "it is not an http(s) URL"),
        ("hooks.example.com/notices", "it is not an http(s) URL"),
        ("https://user:pass@hooks.example.com/", "the URL carries credentials"),
    ],
)
def test_anything_else_is_refused(url: str, why: str) -> None:
    with pytest.raises(RefusedError) as refused:
        webhook(url)
    assert refused.value.why == why
    assert "/services" not in refused.value.what and "pass" not in refused.value.what


def test_the_cli_refuses_a_plain_http_receiver_elsewhere_in_three_lines(
    space: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    replay = str(write_replay(tmp_path / "feed.jsonl", feed()))
    args = ["live", "run", "--work", str(space.root), "--store", "tiny", "--replay", replay]
    flagged = CliRunner().invoke(app, [*args, "--notify-webhook", "http://hooks.example.com/T0/secret"])
    monkeypatch.setenv(NOTIFY_WEBHOOK_ENV, "http://hooks.example.com/T0/secret")
    from_env = CliRunner().invoke(app, args)
    for refused in (flagged, from_env):
        assert refused.exit_code == 4, refused.output
        assert refused.stderr.strip().splitlines() == [
            "error: refused the notice webhook http://hooks.example.com",
            f"  why: {PLAIN_HTTP}",
            "  next: give an https:// URL, or http://127.0.0.1:PORT/ for a receiver on this machine; "
            f"unset {NOTIFY_WEBHOOK_ENV} to turn notices off",
        ]
    assert notices_file(space) == [], "nothing ran"


def test_the_cli_names_the_receiver_and_whether_notices_are_signed(
    space: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    replay = write_replay(tmp_path / "feed.jsonl", feed(LIVE[0], local("2026-01-08T03:00")))
    monkeypatch.setenv(NOTIFY_SECRET_ENV, SECRET.decode())
    args = ["live", "run", "--work", str(space.root), "--store", "tiny", "--replay", str(replay)]
    with Receiver() as receiver:
        shown = CliRunner().invoke(app, [*args, "--notify-webhook", receiver.url], catch_exceptions=False)
    assert shown.exit_code == 0, shown.output
    origin = receiver.url.split("/hooks", 1)[0]
    assert f"notices also go to {origin} (signed)" in shown.output
    assert "token" not in shown.output
