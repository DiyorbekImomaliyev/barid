"""The gate every reading passes: contract, stream, range, duplicate, then its place in event time.

Event time only, never the wall clock, so a replay at any speed gives the same verdicts. The
site's *clock* is the latest reading accepted; the *watermark* trails it by ``hold`` intervals,
and every reading before the watermark is in a closed window, which is what fault detection
reads. A reading is

* ``accepted`` when its window is still open, even out of order (it is sorted into place);
* ``revised`` when it is behind the watermark by no more than ``lateness``: its window reopens
  and the facts derived from it are derived again (one ``window.revised`` event per window);
* ``late`` when it is further behind: kept aside with its reason, never silently dropped;
* ``duplicate`` when its stream already has a reading at that time (a QoS 1 resend): dropped;
* ``rejected`` when it breaks the contract, names a stream the graph does not have, is out of
  range for its unit, is off its stream's clock, or is ahead of the site clock by more than
  ``ahead`` intervals (a publisher whose clock runs ahead would otherwise close every open
  window early).

A stream's health follows from the watermark: ``fresh`` while it reported the last closed
interval, ``stale`` up to ``silent`` intervals behind, ``silent`` beyond, and ``rejecting`` while
its latest messages are refused.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from barid.ingest.wire import ContractError, Delivery, Reading, decode
from barid.obs import log

__all__ = ["RANGES", "Counts", "Gate", "GateConfig", "Gated", "Health", "Stream", "Verdict", "letter_digest"]

Verdict = Literal["accepted", "revised", "duplicate", "late", "rejected"]
Health = Literal["fresh", "stale", "silent", "rejecting"]

RANGES: Mapping[str, tuple[float, float]] = {
    "degC": (-40.0, 90.0),
    "%": (0.0, 100.0),
    "on/off": (0.0, 1.0),
    "kWh": (0.0, 1.0e6),
    "kWh_th": (0.0, 1.0e6),
    "kW": (0.0, 1.0e5),
    "L/s": (0.0, 1.0e5),
    "Pa": (-1.0e4, 1.2e5),  # duct and filter pressure differences, and the weather barometer (~101 kPa)
    "W/m2": (0.0, 1.5e3),
}
"""Physically possible values by unit; a stream in another unit is checked for finiteness only."""


@dataclass(frozen=True, slots=True)
class Stream:
    """A stream the graph has: the Point or Meter that carries it, its unit and its clock."""

    id: str
    node: str
    kind: str
    """``point`` or ``meter``."""
    unit: str | None
    interval: dt.timedelta
    held: bool = False
    """Change of value: it reports only when it changes, so it is never stale or silent."""


@dataclass(frozen=True, slots=True)
class GateConfig:
    hold: int = 1
    """Intervals a window stays open after the clock enters the next one, for readings out of order."""
    lateness: dt.timedelta = dt.timedelta(hours=2)
    """How far behind the watermark a reading still reopens its window."""
    ahead: int = 1
    """Intervals a reading may lead the site clock by."""
    silent: int = 3
    """Intervals behind the watermark after which a stream is silent."""


@dataclass(frozen=True, slots=True)
class Gated:
    verdict: Verdict
    reading: Reading | None = None
    reason: str | None = None
    delivery: Delivery | None = None


@dataclass(slots=True)
class _State:
    last: dt.datetime | None = None
    late: int = 0
    rejects: int = 0
    rejected_since: dt.datetime | None = None
    health: Health | None = None
    since: dt.datetime | None = None


@dataclass(slots=True)
class Counts:
    readings: int = 0
    duplicates: int = 0
    rejects: int = 0
    late: int = 0
    revisions: int = 0


class Gate:
    """The verdict on each delivery, and the event-time state they build up."""

    def __init__(
        self,
        streams: Mapping[str, Stream],
        *,
        site: str,
        watermark: dt.datetime,
        last: Mapping[str, dt.datetime],
        seen: Iterable[tuple[str, dt.datetime]] = (),
        letters: Iterable[str] = (),
        config: GateConfig | None = None,
    ) -> None:
        self.streams = dict(streams)
        self.site = site
        self.config = config or GateConfig()
        self.interval = min((s.interval for s in self.streams.values()), default=dt.timedelta(hours=1))
        self.clock = max([watermark - self.interval, *last.values()])
        self.watermark = max(watermark, _floor(self.clock, self.interval) - self.config.hold * self.interval)
        self._state = {sid: _State(last=last.get(sid)) for sid in self.streams}
        self._seen = set(seen)
        self._letters = set(letters)
        """Fingerprints of the messages already kept aside (rejected or late): a resend is a duplicate."""
        self._revised: set[dt.datetime] = set()
        self.counts = Counts()
        self.unknown: dict[str, tuple[dt.datetime, dt.datetime]] = {}
        """Streams of this site that no Point or Meter carries: their first and last reading time."""
        self._unknown_changed: set[str] = set()

    # --- verdicts ------------------------------------------------------------------------------

    def check(self, delivery: Delivery) -> Gated:
        read = self._read(delivery)
        if isinstance(read, Gated):
            return read
        reading = read
        at = reading.at
        if (reading.stream, at) in self._seen:
            self.counts.duplicates += 1
            why = f"{reading.stream} already has a reading at {reading.ts}"
            return Gated("duplicate", reading, why, delivery)
        if at < self.watermark - self.config.lateness:
            self._letters.add(letter_digest(delivery))
            self._state[reading.stream].late += 1
            self.counts.late += 1
            why = f"{_span(self.watermark - at)} behind the watermark, beyond the lateness allowed"
            return Gated("late", reading, why, delivery)
        verdict: Verdict = "accepted"
        if at < self.watermark:
            verdict = "revised"
            window = _floor(at, self.interval)
            if window not in self._revised:
                self._revised.add(window)
                self.counts.revisions += 1
                log("window.revised", site=self.site, window=window.isoformat(), stream=reading.stream)
        self._accept(reading, at)
        return Gated(verdict, reading, None, delivery)

    def _read(self, delivery: Delivery) -> Reading | Gated:
        """The reading a message carries, or its verdict when it is a resend or is refused outright."""
        if letter_digest(delivery) in self._letters:
            self.counts.duplicates += 1
            return Gated("duplicate", None, "this very message was already kept aside", delivery)
        try:
            reading = decode(delivery.payload, delivery.topic)
        except ContractError as exc:
            return self._reject(None, str(exc), delivery)
        stream = self.streams.get(reading.stream)
        if stream is None or reading.site != self.site:
            return self._reject(None, self._stranger(reading), delivery)
        if why := self._refusal(reading, stream):
            return self._reject(reading, why, delivery)
        return reading

    def _refusal(self, reading: Reading, stream: Stream) -> str | None:
        """Why a reading of a known stream is refused outright: its value, its clock, its time."""
        at = reading.at
        if why := _out_of_range(reading.value, stream.unit):
            return why
        if not stream.held and not _on_clock(at, stream.interval):
            return f"{reading.ts} is off the stream's {_span(stream.interval)} clock"
        if at > self.clock + self.config.ahead * self.interval:
            return f"{reading.ts} is ahead of the site clock {self.clock.isoformat()}"
        return None

    def _accept(self, reading: Reading, at: dt.datetime) -> None:
        self._seen.add((reading.stream, at))
        state = self._state[reading.stream]
        state.last = at if state.last is None else max(state.last, at)
        state.rejected_since = None
        self.counts.readings += 1
        if at > self.clock:
            self.clock = at
            self.watermark = max(
                self.watermark, _floor(self.clock, self.interval) - self.config.hold * self.interval
            )

    def _reject(self, reading: Reading | None, reason: str, delivery: Delivery) -> Gated:
        self._letters.add(letter_digest(delivery))
        self.counts.rejects += 1
        if reading is not None and reading.stream in self._state:
            state = self._state[reading.stream]
            state.rejects += 1
            if state.rejected_since is None:
                state.rejected_since = reading.at
        log("ingest.rejected", level="warning", site=self.site, topic=delivery.topic, reason=reason)
        return Gated("rejected", reading, reason, delivery)

    def _stranger(self, reading: Reading) -> str:
        """Why a reading of another site, or of a stream no Point or Meter carries, is refused."""
        if reading.site != self.site:
            return f"site {reading.site} is not this store's site {self.site}"
        self._unknown(reading)
        return f"unknown stream {reading.stream}: no Point or Meter carries it"

    def _unknown(self, reading: Reading) -> None:
        at = reading.at
        known = self.unknown.get(reading.stream)
        if known is None:
            log(
                "ingest.unknown_stream", level="warning", site=self.site, stream=reading.stream, at=reading.ts
            )
        span = (at, at) if known is None else (min(known[0], at), max(known[1], at))
        if span != known:
            self.unknown[reading.stream] = span
            self._unknown_changed.add(reading.stream)

    def take_unknown(self) -> dict[str, tuple[dt.datetime, dt.datetime]]:
        """Unknown streams first seen, or seen again later, since the last call."""
        changed, self._unknown_changed = self._unknown_changed, set()
        return {stream: self.unknown[stream] for stream in sorted(changed)}

    def close(self) -> None:
        """The feed has ended: every window up to the clock is closed."""
        self.watermark = max(self.watermark, self.clock + self.interval)

    def take_revisions(self) -> set[dt.datetime]:
        """Windows reopened since the last call (the facts derived from them must be derived again)."""
        pending, self._revised = self._revised, set()
        return pending

    # --- health --------------------------------------------------------------------------------

    def health(self) -> dict[str, tuple[Health, dt.datetime | None, _State]]:
        """Each stream's health at the watermark, with the event time it became so.

        Only a change of health moves its time; a stream reporting again is fresh from the
        reading that ended its silence.
        """
        out: dict[str, tuple[Health, dt.datetime | None, _State]] = {}
        for sid, stream in self.streams.items():
            state = self._state[sid]
            health, since = self._classify(stream, state)
            if health != state.health:
                state.health, state.since = health, since
            out[sid] = (health, state.since, state)
        return out

    def _classify(self, stream: Stream, state: _State) -> tuple[Health, dt.datetime | None]:
        if state.rejected_since is not None:
            return "rejecting", state.rejected_since
        if stream.held:
            return "fresh", state.last
        if state.last is None:
            return "silent", None
        behind = self.watermark - state.last
        due = state.last + stream.interval
        if behind > self.config.silent * stream.interval:
            return "silent", due
        if behind > stream.interval:
            return "stale", due
        return "fresh", state.last

    def restore(
        self, sid: str, *, health: str | None, since: dt.datetime | None, late: int, rejects: int
    ) -> None:
        """Carry a stream's health and counts over from the graph after a restart."""
        state = self._state.get(sid)
        if state is None:
            return
        state.late, state.rejects = late, rejects
        if health in ("fresh", "stale", "silent", "rejecting"):
            state.health, state.since = health, since


def letter_digest(delivery: Delivery) -> str:
    """A message's fingerprint: its topic and its exact bytes."""
    return hashlib.sha256(delivery.topic.encode() + b"\0" + delivery.payload).hexdigest()


def _out_of_range(value: float, unit: str | None) -> str | None:
    bounds = RANGES.get(unit or "")
    if bounds is None or bounds[0] <= value <= bounds[1]:
        return None
    return f"value {value:g} is outside {bounds[0]:g} to {bounds[1]:g} {unit}"


def _on_clock(at: dt.datetime, interval: dt.timedelta) -> bool:
    """Whether ``at`` falls on the interval grid of its own local day."""
    midnight = at.replace(hour=0, minute=0, second=0, microsecond=0)
    return (at - midnight) % interval == dt.timedelta(0)


def _floor(at: dt.datetime, interval: dt.timedelta) -> dt.datetime:
    midnight = at.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight + ((at - midnight) // interval) * interval


def _span(delta: dt.timedelta) -> str:
    minutes = delta.total_seconds() / 60
    if minutes >= 60 and math.isclose(minutes % 60, 0):
        return f"{minutes / 60:g} h"
    return f"{minutes:g} min"
