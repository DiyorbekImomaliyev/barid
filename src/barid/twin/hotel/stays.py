"""Who uses the hotel: PMS stays, key-card presence, balcony doors and ballroom bookings.

Everything here is drawn once from the scenario seed, before any physics, and no planted
fault changes it: a fault changes how the building responds to its guests, never the guests.

Stays (the PMS view)
    Each room runs an alternating renewal process over the nights of the period. On a free
    night a stay starts with probability ``q``; its length comes from ``occupancy.stay_nights``.
    With mean stay ``L``, the steady share of rented nights is ``L / (L + (1 - q) / q)``, so
    ``q = 1 / (1 + L (1 - o) / o)`` holds the night's target share ``o`` (the monthly curve, or
    the Ramadan share on Ramadan days). A stay is a room, two dates and a head count: the
    guest is never modelled as a person, so there is nothing personal to leak.

Presence (the GRMS view)
    Inside a stay the guest is in the room from check-in to check-out, minus the absences of
    a staying day: out in the morning and back in the afternoon, out for dinner. Housekeeping
    holds a key card in the slot while it services a room (during the guest's morning
    absence, and once after check-out). Balcony doors open while guests are in, and now and
    then stay open when they go out. Times run on the GRMS clock (10-minute steps).

Bookings
    The ballroom's function bookings (weddings, conferences, gala dinners, Ramadan iftars)
    are drawn per day from the seasonal weekly rates, one event a day at most.
"""

from __future__ import annotations

import datetime as dt
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt

from barid.features.calendar import hijri_date, islamic_year
from barid.twin.hotel.scenario import EventKind, GuestRoomSpec, HotelScenario, ShareWindow

__all__ = [
    "Booking",
    "Clock",
    "Occupants",
    "RoomUse",
    "Stay",
    "draw_bookings",
    "draw_occupants",
    "ramadan_days",
    "season",
]

IntArray = npt.NDArray[np.int64]


def season(day: dt.date) -> Literal["winter", "shoulder", "summer"]:
    """Doha cooling season of a day, as the campus reports it (summer Jun-Sep)."""
    if 6 <= day.month <= 9:
        return "summer"
    return "shoulder" if day.month in {4, 5, 10, 11} else "winter"


def ramadan_days(start: dt.date, end: dt.date) -> frozenset[dt.date]:
    """Every Ramadan day between ``start`` and ``end`` (announced Qatari dates where known)."""
    days: set[dt.date] = set()
    for hijri_year in range(hijri_date(start)[0], hijri_date(end)[0] + 1):
        year = islamic_year(hijri_year)
        n = (year.eid_al_fitr - year.ramadan_start).days
        days |= {year.ramadan_start + dt.timedelta(days=i) for i in range(n)}
    return frozenset(d for d in days if start <= d <= end)


@dataclass(frozen=True, slots=True)
class Clock:
    """The GRMS clock: fixed steps from local midnight of the first day."""

    start: dt.date
    days: int
    step_minutes: int

    @property
    def steps_per_day(self) -> int:
        return 1440 // self.step_minutes

    @property
    def steps_per_hour(self) -> int:
        return 60 // self.step_minutes

    @property
    def n_steps(self) -> int:
        return self.days * self.steps_per_day

    def at(self, day: int, minute: float) -> int:
        """The step of ``minute`` after midnight on day ``day`` (rounded down to the clock)."""
        return day * self.steps_per_day + int(minute) // self.step_minutes

    def day_of(self, date: dt.date) -> int:
        return (date - self.start).days


@dataclass(frozen=True, slots=True)
class Stay:
    """One PMS stay. ``check_in`` and ``check_out`` are GRMS steps; the guest's preferred set
    point drives the room but never leaves the simulation."""

    room: int
    status: Literal["rented", "out_of_order"]
    arrive: dt.date
    depart: dt.date
    guests: int
    check_in: int
    check_out: int
    setpoint_c: float


@dataclass(frozen=True, slots=True)
class RoomUse:
    """One room's stays and what its sensors see, as ``[start, end)`` step intervals."""

    stays: tuple[Stay, ...]
    presence: tuple[tuple[int, int, int], ...]
    """(start, end, people): a guest party or a housekeeper with a key card in the slot."""
    door: tuple[tuple[int, int], ...]
    """Balcony door open."""


@dataclass(frozen=True, slots=True)
class Occupants:
    clock: Clock
    rooms: tuple[RoomUse, ...]
    """One per guest room, in :attr:`HotelScenario.guest_rooms` order."""

    @property
    def stays(self) -> list[Stay]:
        return [stay for room in self.rooms for stay in room.stays]


@dataclass(frozen=True, slots=True)
class Booking:
    """A function booking of the ballroom (an ``Event -[:BOOKS]-> Room``)."""

    id: str
    kind: str
    name: str
    start: dt.datetime
    end: dt.datetime
    attendance: int


class _Draws:
    """Uniform draws from one seeded stream, taken in blocks so scalar use stays cheap."""

    def __init__(self, seed: int, *keys: str | int) -> None:
        parts = [zlib.crc32(k.encode()) if isinstance(k, str) else k for k in keys]
        self._rng = np.random.default_rng([seed, *parts])
        self._block: list[float] = []

    def u(self) -> float:
        if not self._block:
            self._block = self._rng.random(4096).tolist()[::-1]
        return self._block.pop()

    def between(self, low: float, high: float) -> float:
        return low + (high - low) * self.u()

    def chance(self, p: float) -> bool:
        return self.u() < p

    def pick(self, weights: Sequence[float]) -> int:
        target, total = self.u() * sum(weights), 0.0
        for i, w in enumerate(weights):
            total += w
            if target < total:
                return i
        return len(weights) - 1

    def normal(self, mean: float, sd: float) -> float:
        return float(self._rng.normal(mean, sd))


def _minute(draws: _Draws, windows: Sequence[ShareWindow]) -> float:
    w = windows[draws.pick([x.share for x in windows])]
    return draws.between(w.start, w.end - 1)


def _targets(hotel: HotelScenario, clock: Clock, ramadan: frozenset[dt.date]) -> list[float]:
    occ = hotel.occupancy
    days = (clock.start + dt.timedelta(days=d) for d in range(clock.days))
    return [occ.ramadan if day in ramadan else occ.monthly[day.month - 1] for day in days]


def _blocks(hotel: HotelScenario, room: GuestRoomSpec, clock: Clock) -> list[tuple[int, int]]:
    """Out-of-order day ranges ``[first, last]`` of a room."""
    return [
        (clock.day_of(o.start), clock.day_of(o.end))
        for o in hotel.occupancy.out_of_order
        if o.levels[0] <= room.level <= o.levels[1]
    ]


class _RoomDraw:
    """Stays and sensor intervals of one guest room."""

    def __init__(self, hotel: HotelScenario, index: int, clock: Clock, ramadan: frozenset[dt.date]) -> None:
        self.hotel, self.index, self.clock, self.ramadan = hotel, index, clock, ramadan
        self.room = hotel.guest_rooms[index]
        self.d = _Draws(hotel.seed, "guest-room", index)
        self.stays: list[Stay] = []
        self.presence: list[tuple[int, int, int]] = []
        self.door: list[tuple[int, int]] = []

    def run(self, targets: list[float]) -> None:
        occ, clock = self.hotel.occupancy, self.clock
        nights, weights = list(occ.stay_nights), list(occ.stay_nights.values())
        blocks = _blocks(self.hotel, self.room, clock)
        day = 0
        while day < clock.days:
            block = next(((a, b) for a, b in blocks if a <= day <= b), None)
            if block is not None:
                self._out_of_order(*block)
                day = block[1] + 1
                continue
            o = targets[day]
            if not self.d.chance(1.0 / (1.0 + occ.mean_stay_nights * (1.0 - o) / o)):
                day += 1
                continue
            depart = day + nights[self.d.pick(weights)]
            depart = min([depart, *(a for a, _ in blocks if a > day)])
            self._rented(day, depart)
            day = depart

    def _out_of_order(self, first: int, last: int) -> None:
        clock = self.clock
        self.stays.append(
            Stay(
                room=self.index,
                status="out_of_order",
                arrive=clock.start + dt.timedelta(days=first),
                depart=clock.start + dt.timedelta(days=last + 1),
                guests=0,
                check_in=clock.at(first, 0),
                check_out=clock.at(last + 1, 0),
                setpoint_c=self.hotel.grms.default_comfort_c,
            )
        )

    def _rented(self, arrive: int, depart: int) -> None:
        hotel, clock, d = self.hotel, self.clock, self.d
        occ, grms = hotel.occupancy, hotel.grms
        sp = grms.guest_setpoint_c
        check_in = clock.at(arrive, _minute(d, occ.arrival))
        check_out = clock.at(depart, _minute(d, occ.departure))
        guests = 1 + int(d.u() * self.room.beds)
        setpoint = round(2.0 * min(max(d.normal(sp.mean, sp.sd), sp.low), sp.high)) / 2.0
        self.stays.append(
            Stay(
                room=self.index,
                status="rented",
                arrive=clock.start + dt.timedelta(days=arrive),
                depart=clock.start + dt.timedelta(days=depart),
                guests=guests,
                check_in=check_in,
                check_out=check_out,
                setpoint_c=setpoint,
            )
        )
        absences: list[tuple[int, int]] = []
        for day in range(arrive, min(depart, clock.days)):
            absences += self._absences(day, arrive, check_in)
        here = check_in
        for leave, back in sorted(absences):
            if leave > here:
                self.presence.append((here, leave, guests))
            here = max(here, back)
        if check_out > here:
            self.presence.append((here, check_out, guests))
        self._housekeeping(absences, check_out)
        if self.room.balcony:
            self._doors(arrive, depart, check_in, check_out, absences)

    def _absences(self, day: int, arrive: int, check_in: int) -> list[tuple[int, int]]:
        """The guest's absences on ``day`` (the departure day has none: they leave at check-out)."""
        clock, d, out = self.clock, self.d, self.hotel.occupancy.day_out
        date = clock.start + dt.timedelta(days=day)
        absences: list[tuple[int, int]] = []
        back = clock.at(day, 0)
        if day > arrive:
            morning = out.ramadan_morning if date in self.ramadan else out.morning
            if d.chance(morning):
                leave = clock.at(day, d.between(8 * 60, 11 * 60))
                back = clock.at(day, d.between(13 * 60, 19 * 60))
                absences.append((leave, back))
        evening = out.evening * (0.6 if day == arrive else 1.0)
        if d.chance(evening):
            leave = max(clock.at(day, d.between(19 * 60 + 30, 21 * 60)), back + 1, check_in + 1)
            back = clock.at(day, d.between(21 * 60 + 30, 23 * 60 + 50))
            if back > leave:
                absences.append((leave, back))
        return absences

    def _housekeeping(self, absences: list[tuple[int, int]], check_out: int) -> None:
        clock, d = self.clock, self.d
        low, high = self.hotel.occupancy.housekeeping_min
        steps = clock.step_minutes
        for leave, back in absences:
            start = leave + int(d.between(30, 90)) // steps
            end = start + max(int(d.between(low, high)) // steps, 1)
            if end < back:
                self.presence.append((start, end, 1))
        start = check_out + int(d.between(60, 180)) // steps
        self.presence.append((start, start + max(int(d.between(low, high)) // steps, 1), 1))

    def _doors(
        self, arrive: int, depart: int, check_in: int, check_out: int, absences: list[tuple[int, int]]
    ) -> None:
        clock, d, balcony = self.clock, self.d, self.hotel.occupancy.balcony
        steps = clock.step_minutes
        for day in range(arrive, min(depart + 1, clock.days)):
            date = clock.start + dt.timedelta(days=day)
            if d.chance(getattr(balcony, season(date))):
                start = clock.at(day, d.between(7 * 60, 21 * 60))
                end = start + max(int(d.between(*balcony.open_min)) // steps, 1)
                inside = check_in <= start and end <= check_out
                if inside and not any(a < end and start < b for a, b in absences):
                    self.door.append((start, end))
        for leave, back in absences:
            if d.chance(balcony.left_open):
                self.door.append((leave, back))


def draw_occupants(hotel: HotelScenario) -> Occupants:
    """Every stay and sensor interval of the period, room by room (each room its own stream)."""
    clock = Clock(hotel.start, (hotel.end - hotel.start).days + 1, hotel.grms.step_minutes)
    ramadan = ramadan_days(hotel.start, hotel.end)
    targets = _targets(hotel, clock, ramadan)
    rooms: list[RoomUse] = []
    for index in range(len(hotel.guest_rooms)):
        draw = _RoomDraw(hotel, index, clock, ramadan)
        draw.run(targets)
        end = clock.n_steps
        presence = tuple((a, min(b, end), n) for a, b, n in draw.presence if a < end and b > a)
        door = tuple((a, min(b, end)) for a, b in sorted(draw.door) if a < end and b > a)
        rooms.append(RoomUse(stays=tuple(draw.stays), presence=presence, door=door))
    return Occupants(clock=clock, rooms=tuple(rooms))


def _book(kind: EventKind, day: dt.date, draws: _Draws, tz: dt.tzinfo, booking_id: str) -> Booking:
    first, last = kind.start
    start_min = 30 * round(draws.between(first, last) / 30)
    hours = 0.5 * round(2 * draws.between(*kind.hours))
    start = dt.datetime.combine(day, dt.time(0, 0), tzinfo=tz) + dt.timedelta(minutes=start_min)
    return Booking(
        id=booking_id,
        kind=kind.kind,
        name=kind.name,
        start=start,
        end=start + dt.timedelta(hours=hours),
        attendance=int(draws.between(kind.attendance[0], kind.attendance[1] + 1)),
    )


def draw_bookings(hotel: HotelScenario, tz: dt.tzinfo) -> tuple[Booking, ...]:
    """The ballroom's bookings over the period: at most one a day, weddings first."""
    draws = _Draws(hotel.seed, "function-space")
    ramadan = ramadan_days(hotel.start, hotel.end)
    order = sorted(
        hotel.function_space.kinds, key=lambda k: ("wedding", "banquet", "conference").index(k.kind)
    )
    bookings: list[Booking] = []
    day = hotel.start
    while day <= hotel.end:
        key = "ramadan" if day in ramadan else season(day)
        for kind in order:
            rate = kind.per_week[key] / len(kind.days)
            if day.isoweekday() in kind.days and draws.chance(rate):
                bookings.append(_book(kind, day, draws, tz, f"EV-BALLROOM-{day.isoformat()}"))
                break
        day += dt.timedelta(days=1)
    return tuple(bookings)
