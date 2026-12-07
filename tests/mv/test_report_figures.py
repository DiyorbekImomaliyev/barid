"""One fact, one value: the measurement reports print each fix's electricity figures exactly as the app
shows them from the committed stores.

The app reads ``web_savings_outcomes`` (Savings and its report) and ``web_today_outcome`` (Review's
Measured stage) and shows whole kWh with the browser's ``Math.round``; the reports under
``reports/mv/`` are written by ``barid mv verify``. Both round the value the Outcome stores, once, half
up (:func:`barid.mv.impact.whole_kwh`). The browser's half of the check is ``web/e2e/facts.spec.ts``
(one value on every screen) and ``web/e2e/savings.spec.ts`` (the screen against the bundle).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import relate

from barid.catalog import Catalog
from barid.mv.impact import whole_kwh

REPO = Path(__file__).resolve().parents[2]
CATALOG = Catalog.load(REPO / "queries")
SITES = {"campus": REPO / "stores" / "qa-doh-campus.rl", "hotel": REPO / "stores" / "qa-doh-hotel.rl"}
_HEADLINE = re.compile(r"^\| Electricity saved, plant \|(.*)\|$", re.MULTILINE)


def _shown(kwh: float | None) -> str:
    """A figure as the app shows it: whole kWh, rounded half up, grouped by thousands."""
    assert kwh is not None
    return f"{whole_kwh(kwh):,}"


@pytest.fixture(scope="module")
def outcomes() -> list[tuple[str, dict[str, Any], dict[str, Any] | None]]:
    """(site, a web_savings_outcomes row, web_today_outcome's outcome for the same fix on any card whose
    Measured stage lists it, or None) per measured fix."""
    missing = [s for s, p in SITES.items() if not p.exists()]
    if missing:
        pytest.skip(f"stores not built: {missing}")
    found = []
    for site, path in SITES.items():
        db = relate.connect(str(path), read_only=True)
        try:
            measured: dict[str, dict[str, Any]] = {}
            for card in db.execute("MATCH (c:InboxItem) RETURN c.id AS id ORDER BY id").fetchall():
                for m in db.execute(
                    CATALOG.get("web_today_outcome").statement, {"card": card["id"]}
                ).fetchall():
                    if m["outcome"] is not None:
                        measured.setdefault(m["work_order"]["id"], m["outcome"])
            for row in db.execute(CATALOG.get("web_savings_outcomes").statement, {"limit": 50}).fetchall():
                found.append((site, dict(row), measured.get(row["intervention"])))
        finally:
            db.close()
    assert found
    return found


def test_the_rule_rounds_the_stored_value_half_up() -> None:
    assert [whole_kwh(x) for x in (41343.5, 8924.5, 41343.46, 10785.5, -26493.6, -26493.5)] == [
        41344,
        8925,
        41343,
        10786,
        -26494,
        -26493,
    ]


def test_each_report_prints_the_figures_the_app_shows(
    outcomes: list[tuple[str, dict[str, Any], Any]],
) -> None:
    for site, row, _ in outcomes:
        report = REPO / "reports" / "mv" / f"{site}_{row['intervention']}.md"
        [cells] = _HEADLINE.findall(report.read_text("utf-8"))
        unit, *building = (c.strip() for c in cells.split("|"))
        o = row["outcome"]
        low, high = _shown(o["ci_low_cal_elec"]), _shown(o["ci_high_cal_elec"])
        assert unit == f"**{_shown(o['saved_kwh_elec'])} kWh** ({low} to {high})", report.name
        w = row["whole_building"]
        if building and w["saved_kwh"] is not None:
            expected = f"**{_shown(w['saved_kwh'])} kWh**"
            if w["ci_low_cal"] is not None:
                expected += f" ({_shown(w['ci_low_cal'])} to {_shown(w['ci_high_cal'])})"
            assert building[0].startswith(expected), report.name


def test_review_and_savings_read_one_interval(outcomes: list[tuple[str, dict[str, Any], Any]]) -> None:
    checked = 0
    for _, row, today in outcomes:
        if today is None:
            continue
        o = row["outcome"]
        assert (today["kwh"], today["low"], today["high"]) == (
            o["saved_kwh_elec"],
            o["ci_low_cal_elec"],
            o["ci_high_cal_elec"],
        ), row["intervention"]
        checked += 1
    assert checked


def test_mv_outcomes_carries_the_fit_and_the_building_meter() -> None:
    """The fields the screens and the recorded answers quote, read from the Outcome as M&V wrote it."""
    for site, path in SITES.items():
        db = relate.connect(str(path), read_only=True)
        try:
            found = db.execute(CATALOG.get("mv_outcomes").statement, {"limit": 50}).fetchall()
        finally:
            db.close()
        rows = {r["intervention"]: dict(r) for r in found}
        fit = ("r2", "n_baseline", "n_reporting", "n_params", "option")
        for row in rows.values():
            assert all(row[k] is not None for k in fit), site
            assert row["saved_kwh"] == pytest.approx(row["baseline_kwh"] - row["actual_kwh"], abs=0.2), site
        if site == "hotel":
            i3 = rows["I3"]
            assert (i3["whole_building_meter"], i3["whole_building_verdict"]) == ("HTL-M-CHW", "inconclusive")
            assert i3["whole_building_verdict_reason"].startswith("No calibrated interval")
