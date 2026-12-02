"""The guest-room estimate holds against the simulated hotel's truth wherever a card carries it.

Reads the table the committed report prints ("Guest rooms: an engineering estimate against the
simulated truth" in ``reports/fdd/hotel_scenarios.md``). The truth only checks the method: a rule
carries a number on its cards (:data:`barid.fdd.estimate.CHECKED_ROOM_RULES`) only when every
planted fault of it with an estimate holds its truth inside the stated range.
"""

from __future__ import annotations

from pathlib import Path

from barid.fdd.estimate import CHECKED_ROOM_RULES, ROOM_RULES

REPORT = Path(__file__).resolve().parents[2] / "reports" / "fdd" / "hotel_scenarios.md"
HEADING = "### Guest rooms: an engineering estimate against the simulated truth"


def _number(text: str) -> float | None:
    text = text.strip()
    return None if text in {"-", "none"} else float(text.replace(",", ""))


def _table() -> list[dict[str, str]]:
    rows: list[str] = []
    for line in REPORT.read_text(encoding="utf-8").split(HEADING, 1)[1].splitlines():
        if line.startswith("|"):
            rows.append(line)
        elif rows:
            break
    head = [h.strip() for h in rows[0].strip("|").split("|")]
    return [dict(zip(head, [c.strip() for c in r.strip("|").split("|")], strict=True)) for r in rows[2:]]


def test_every_rule_that_carries_a_number_holds_its_truth_inside_its_range() -> None:
    table = _table()
    assert [r["Fault"] for r in table] == ["H1", "H2", "H7", "H8"]
    for row in table:
        rule = row["Rule"].strip("`")
        estimate, truth = _number(row["Estimate"]), _number(row["Truth"])
        span = row["Range"]
        held = False
        if estimate is not None and truth is not None and span != "-":
            low, high = (float(x.replace(",", "")) for x in span.split(" to "))
            held = low <= truth <= high
            assert row["Truth in range"] == ("yes" if held else "no"), row
        carried = rule in CHECKED_ROOM_RULES
        assert row["Cards carry a number"] == ("yes" if carried else "no"), row
        if carried:
            assert held, f"{row['Fault']}: {rule} carries a number but its truth is outside {span}"
        elif rule in ROOM_RULES:
            assert not held or estimate is None, f"{rule} held its range: say so and let it carry a number"


def test_a_rule_without_a_number_says_why_in_the_report() -> None:
    text = REPORT.read_text(encoding="utf-8").split(HEADING, 1)[1]
    for rule in sorted(ROOM_RULES - CHECKED_ROOM_RULES):
        assert f"- `{rule}` (" in text, rule
