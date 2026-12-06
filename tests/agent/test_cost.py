"""The price table against what the recorded sessions were billed, and the per-call figures."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from barid.agent.cost import MAX_OUTPUT_TOKENS, PRICES, SIDE_CALL_USD, tokens_cost, turn_ceiling, turn_cost
from barid.agent.guard import READ_CYPHER
from barid.agent.session import MODEL_ROWS_CHARS, SessionRecord, carried_by, load_session, result_facts
from barid.agent.settings import ALLOWED_MODELS, SESSIONS

RECORDED = sorted(SESSIONS.glob("*.json"))


def test_every_allowed_model_has_a_price() -> None:
    assert set(ALLOWED_MODELS) <= set(PRICES)


@pytest.mark.parametrize("path", RECORDED, ids=[p.stem for p in RECORDED])
def test_the_prices_reproduce_what_each_recorded_session_was_billed(path: Path) -> None:
    record = load_session(path)
    usage = record.usage
    assert usage.cost_usd is not None
    computed = (
        tokens_cost(
            record.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_write=usage.cache_creation_tokens,
            cache_read=usage.cache_read_tokens,
        )
        + SIDE_CALL_USD
    )
    assert computed == pytest.approx(usage.cost_usd, abs=0.0005)


def test_a_turn_is_priced_from_the_api_usage_block() -> None:
    usage = {
        "input_tokens": 10,
        "output_tokens": 1000,
        "cache_creation_input_tokens": 2000,
        "cache_read_input_tokens": 50_000,
    }
    assert turn_cost("claude-opus-5-5", usage) == pytest.approx((40 + 20_000 + 16_000 + 10_000) / 1e6)
    assert turn_cost("claude-opus-5-5", {}) == 0
    with pytest.raises(ValueError, match="no price"):
        turn_cost("gpt", usage)


def test_the_turn_past_a_cap_is_bounded_by_the_output_limit() -> None:
    ceiling = turn_ceiling("claude-opus-5-5", context_tokens=100_000, new_tokens=20_000)
    assert ceiling == pytest.approx((MAX_OUTPUT_TOKENS * 20 + 20_000 * 8 + 100_000 * 0.2) / 1e6)


def test_a_long_result_shows_the_model_whole_rows_up_to_the_limit_and_the_digest_covers_all() -> None:
    rows = [{"id": f"HTL-Z{n:04d}", "note": "x" * 200} for n in range(1000)]
    facts = result_facts(READ_CYPHER, json.dumps({"columns": ["id", "note"], "rows": rows}))
    shown = json.loads(facts.model_text or "")
    assert len(facts.model_text or "") <= MODEL_ROWS_CHARS
    assert facts.row_count == shown["row_count"] == 1000
    assert shown["rows"] == rows[: len(shown["rows"])] and 0 < len(shown["rows"]) < 1000
    assert shown["rows_left_out"].startswith(f"{1000 - len(shown['rows'])} of 1000 rows")
    whole = result_facts(READ_CYPHER, json.dumps({"columns": ["id", "note"], "rows": rows[:5]}))
    assert "rows_left_out" not in json.loads(whole.model_text or "")
    assert facts.digest != whole.digest


def _record(site: str | None, as_of: str | None) -> SessionRecord:
    data = json.loads(RECORDED[0].read_text(encoding="utf-8"))
    return SessionRecord.model_validate({**data, "site": site, "as_of": as_of})


def test_a_store_carries_the_sessions_of_its_own_site_up_to_its_last_day() -> None:
    end_2025, end_2026 = dt.date(2025, 12, 31), dt.date(2026, 10, 31)
    campus_2025 = _record("QA-DOH", "2025-12-31")
    campus_2026 = _record("QA-DOH", "2026-10-31")
    hotel = _record("QA-DOH-HOTEL", "2026-10-31")
    assert carried_by(campus_2025, sites={"QA-DOH"}, last_day=end_2025)
    assert carried_by(campus_2025, sites={"QA-DOH"}, last_day=end_2026)
    assert not carried_by(campus_2026, sites={"QA-DOH"}, last_day=end_2025)
    assert not carried_by(hotel, sites={"QA-DOH"}, last_day=end_2026)
    assert carried_by(hotel, sites={"QA-DOH-HOTEL"}, last_day=end_2026)
    assert carried_by(_record(None, "2025-12-31"), sites={"QA-DOH-HOTEL"}, last_day=end_2026)
