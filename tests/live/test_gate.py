"""The gate on its own: each message's verdict, and the clock, watermark and health they move."""

from __future__ import annotations

import datetime as dt
import random
from typing import Any

import pytest
from _twin import HOUR, LIVE, SITE, STREAMS, feed, fuzz, local, payload

from barid import obs
from barid.ingest.gate import Gate, GateConfig, Stream
from barid.ingest.wire import Delivery, encode, reading_topic

UNITS = {"fan": "on/off", "ccv": "%", "sat": "degC", "zt": "degC", "m1": "kWh_th"}


def gate(**config: Any) -> Gate:
    streams = {s: Stream(s, f"P-{s}", "point", UNITS[s], HOUR) for s in STREAMS}
    last = dict.fromkeys(STREAMS, LIVE[0] - HOUR)
    return Gate(streams, site=SITE, watermark=LIVE[0], last=last, config=GateConfig(**config))


def delivery(message: dict[str, Any] | bytes, topic: str | None = None, token: int = 0) -> Delivery:
    if isinstance(message, bytes):
        return Delivery(topic=topic or reading_topic(SITE, "sat"), payload=message, token=token, received=0.0)
    topic = topic or reading_topic(str(message.get("site", SITE)), str(message.get("stream", "sat")))
    return Delivery(topic=topic, payload=encode(message), token=token, received=0.0)


def test_in_order_readings_move_the_clock_and_hold_the_watermark_one_interval_behind() -> None:
    g = gate()
    for message in feed(LIVE[0], local("2026-01-08T03:00")):
        assert g.check(delivery(message)).verdict == "accepted"
    assert g.clock == local("2026-01-08T02:00")
    assert g.watermark == local("2026-01-08T01:00")
    g.close()
    assert g.watermark == local("2026-01-08T03:00")


def test_f2_readings_out_of_order_within_the_hold_are_buffered_without_a_revision() -> None:
    """The next hour's readings arrive before the rest of this hour's: nothing is reopened."""
    g = gate()
    hour0 = feed(LIVE[0], LIVE[0] + HOUR)
    hour1 = feed(LIVE[0] + HOUR, LIVE[0] + 2 * HOUR)
    for message in [hour0[0], *hour1[:3], *hour0[1:], *hour1[3:]]:
        assert g.check(delivery(message)).verdict == "accepted"
    assert g.counts.revisions == 0 and g.take_revisions() == set()


def test_f17_a_reading_stamped_ahead_of_the_site_clock_is_rejected_and_moves_nothing() -> None:
    g = gate()
    for message in feed(LIVE[0], LIVE[0] + 2 * HOUR):
        g.check(delivery(message))
    clock, watermark = g.clock, g.watermark
    future = payload("sat", clock + 2 * HOUR)
    gated = g.check(delivery(future))
    assert (
        gated.verdict == "rejected" and gated.reason is not None and "ahead of the site clock" in gated.reason
    )
    assert (g.clock, g.watermark) == (clock, watermark)
    assert g.check(delivery(payload("sat", clock + HOUR))).verdict == "accepted", (
        "one interval ahead is the next hour"
    )


def test_f1_a_duplicate_is_dropped_and_counted() -> None:
    g = gate()
    message = feed()[0]
    assert g.check(delivery(message, token=1)).verdict == "accepted"
    again = g.check(delivery(message, token=2))
    assert again.verdict == "duplicate" and g.counts.duplicates == 1 and g.counts.readings == 1


def test_f1_a_resent_rejected_message_is_a_duplicate_not_a_second_reject() -> None:
    g = gate()
    bad = payload("sat", LIVE[0], value=500.0)
    assert g.check(delivery(bad)).verdict == "rejected"
    assert g.check(delivery(bad)).verdict == "duplicate"
    assert (g.counts.rejects, g.counts.duplicates) == (1, 1)


def test_f3_a_reading_behind_the_watermark_within_lateness_reopens_its_window_once() -> None:
    g = gate()
    for message in feed(LIVE[0], local("2026-01-08T04:00")):
        if not (message["stream"] in ("zt", "sat") and message["ts"].startswith("2026-01-08T01:00")):
            g.check(delivery(message))
    assert g.watermark == local("2026-01-08T02:00")
    with obs.capture() as seen:
        assert g.check(delivery(payload("zt", local("2026-01-08T01:00")))).verdict == "revised"
        assert g.check(delivery(payload("sat", local("2026-01-08T01:00")))).verdict == "revised"
    assert g.take_revisions() == {local("2026-01-08T01:00")}
    assert len(seen.named("window.revised")) == 1 and g.counts.revisions == 1


def test_f4_a_reading_later_than_the_lateness_is_late_and_counted_on_its_stream() -> None:
    g = gate()
    for message in feed(LIVE[0], local("2026-01-08T06:00")):
        if not (message["stream"] == "zt" and message["ts"].startswith("2026-01-08T01:00")):
            g.check(delivery(message))
    assert g.watermark == local("2026-01-08T04:00")
    gated = g.check(delivery(payload("zt", local("2026-01-08T01:00"), value=25.0)))
    assert gated.verdict == "late" and gated.reason is not None and "beyond the lateness" in gated.reason
    _, _, state = g.health()["zt"]
    assert state.late == 1 and g.counts.late == 1
    assert g.check(delivery(payload("zt", local("2026-01-08T01:00"), value=25.0))).verdict == "duplicate"


def test_f6_an_unknown_stream_is_rejected_and_announced_once() -> None:
    g = gate()
    with obs.capture() as seen:
        for at in (LIVE[0], LIVE[0] + HOUR, LIVE[0] + 2 * HOUR):
            gated = g.check(delivery(payload("ghost", at, value=1.0), topic=reading_topic(SITE, "ghost")))
            assert (
                gated.verdict == "rejected"
                and gated.reason is not None
                and "unknown stream ghost" in gated.reason
            )
    assert len(seen.named("ingest.unknown_stream")) == 1
    assert g.take_unknown() == {"ghost": (LIVE[0], LIVE[0] + 2 * HOUR)}
    assert g.take_unknown() == {}


def test_f7_a_stream_that_stops_turns_stale_then_silent_after_three_intervals() -> None:
    g = gate()
    for message in feed(LIVE[0], local("2026-01-08T10:00")):
        if not (message["stream"] == "zt" and message["ts"] >= "2026-01-08T03:00"):
            g.check(delivery(message))
    health, since, _ = g.health()["zt"]
    assert g.watermark - local("2026-01-08T02:00") > 3 * HOUR
    assert (health, since) == ("silent", local("2026-01-08T03:00"))
    assert g.health()["sat"][0] == "fresh"


def test_a_rejected_value_marks_its_stream_rejecting_until_a_good_one_arrives() -> None:
    g = gate()
    g.check(delivery(payload("sat", LIVE[0], value=-273.0)))
    assert g.health()["sat"][0] == "rejecting"
    g.check(delivery(payload("sat", LIVE[0])))
    assert g.health()["sat"][0] == "fresh"


@pytest.mark.parametrize("seed", range(5))
def test_f5_fuzzed_payloads_never_raise_and_every_reject_has_a_reason(seed: int) -> None:
    g = gate()
    for message in feed(LIVE[0], LIVE[0] + HOUR):
        g.check(delivery(message))
    verdicts: dict[str, int] = {}
    rng = random.Random(seed)  # noqa: S311
    for i, (topic, raw) in enumerate(fuzz(rng, LIVE[0] + HOUR)):
        gated = g.check(Delivery(topic=topic, payload=raw, token=i, received=0.0))
        verdicts[gated.verdict] = verdicts.get(gated.verdict, 0) + 1
        if gated.verdict == "rejected":
            assert gated.reason and gated.reason.strip()
    assert set(verdicts) <= {"accepted", "rejected", "duplicate", "late", "revised"}
    assert verdicts["rejected"] > 300 and verdicts.get("accepted", 0) < 5
    assert g.clock <= LIVE[0] + 2 * HOUR, "no malformed message moved the site clock beyond one interval"


def test_f5_a_reading_off_its_stream_clock_is_rejected() -> None:
    g = gate()
    gated = g.check(delivery(payload("sat", LIVE[0] + dt.timedelta(minutes=17))))
    assert gated.verdict == "rejected" and gated.reason is not None and "clock" in gated.reason
