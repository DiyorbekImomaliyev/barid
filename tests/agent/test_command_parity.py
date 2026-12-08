"""Command parity: the committed fixture is what Python's command path leaves in the campus graph.

``scripts/command_parity.py`` applies a fixed command sequence to a copy of the campus store and
writes ``fixtures/command_parity.json``. The browser applies the same sequence to its own copy of
the campus bundle and checks the same file (``web/src/lib/commands.test.ts``), so the two sides
meet in one committed expectation.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from barid.agent.digest import canonical, digest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "command_parity.py"
FIXTURE = Path(__file__).parent / "fixtures" / "command_parity.json"
CONTRACT = REPO / "queries" / "contract"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("command_parity", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(json.loads((CONTRACT / f"{name}.schema.json").read_text("utf-8")))


@pytest.fixture(scope="module")
def committed() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text("utf-8"))


def test_the_fixture_is_what_python_leaves_today(committed: dict[str, Any]) -> None:
    script = _script()
    if not script.STORE.exists():
        pytest.skip("campus store not built")
    assert json.loads(json.dumps(script.expectation())) == committed, "run scripts/command_parity.py"


def test_the_sequence_covers_every_outcome_and_a_valid_chain(committed: dict[str, Any]) -> None:
    commands, events = committed["commands"], committed["events"]
    for command in commands:
        assert not list(_validator("command").iter_errors(command)), command["id"]
    # The last two: a card approved again after its approval was withdrawn, then that withdrawal replayed.
    assert committed["outcomes"] == ["applied"] * 6 + ["replayed", "refused", "applied", "replayed"]
    assert {c["kind"] for c in commands} >= {"approve", "dismiss", "withdraw", "expect", "retract"}

    applied = [c for c, o in zip(commands, committed["outcomes"], strict=True) if o == "applied"]
    assert [e["kind"] for e in events] == ["decided"] * 3 + [
        "feedback_added",
        "decided",
        "feedback_retracted",
        "decided",
    ]
    # The events continue the chain the store was built with: the first names that head.
    head = committed["head"]
    assert head is not None, "the campus store ships its build-time ledger"
    seq, prev = head["seq"], head["hash"]
    for event, payload in zip(events, applied, strict=True):
        assert not list(_validator("ledger_event").iter_errors(event)), event["id"]
        body = {k: v for k, v in event.items() if k != "hash"}
        seq += 1
        assert event["seq"] == seq and event["hash"] == digest(body) and event["prev_hash"] == prev
        assert event["payload_json"] == canonical(payload) and event["at"] == payload["at"]
        prev = event["hash"]


def test_memory_scenarios_reach_every_flag_and_every_outcome_is_applied(committed: dict[str, Any]) -> None:
    scenarios = committed["memory"]
    assert len(scenarios) >= 10
    for scenario in scenarios:
        for command in scenario["commands"]:
            assert not list(_validator("command").iter_errors(command)), command["id"]
        assert {s["outcome"] for s in scenario["steps"]} == {"applied"}, scenario["name"]
    cards = [c for s in scenarios for step in s["steps"] for c in step["cards"]]
    assert {k for c in cards for k, v in c["flags"].items() if v} == {
        "suppressed_by",
        "rank_lowered_by",
        "conflict",
        "review_due",
    }
    # A safety-floor card is lowered, never suppressed.
    assert all(c["state"] == "new" for c in cards if c["flags"]["rank_lowered_by"])


def test_a_card_that_holds_a_comfort_breach_is_never_kept_quiet(committed: dict[str, Any]) -> None:
    """A card of one cause can lead with a waste finding and also hold a too-cold one: a note
    about its unit lowers its rank and leaves it in front of the manager."""
    by_name = {s["name"]: s for s in committed["memory"]}
    scenario = by_name[
        "a note on a card that also holds a comfort breach lowers the rank and never suppresses"
    ]
    # The card the scenario's note is on; the store's own decided and quiet cards are beside it.
    targets = {c["target"] for c in scenario["commands"]}
    (card,) = [c for c in scenario["steps"][-1]["cards"] if c["id"] in targets]
    assert card["state"] == "new" and card["flags"]["suppressed_by"] is None
    assert card["flags"]["rank_lowered_by"] is not None
