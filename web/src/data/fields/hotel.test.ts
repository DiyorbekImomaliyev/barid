import { describe, expect, it } from "vitest";

import type { InboxCard } from "@/data/contract";
import type { Tower } from "@/data/hotel";
import type { Row } from "@/relate/types";

import {
  aboveLimit,
  countsOf,
  covers,
  explainRules,
  findingsOf,
  floorsWords,
  hourKey,
  localOf,
  readingAt,
  readingsOf,
  readingsSpan,
  roomsOfCards,
  floorBands,
  occupiedAt,
  roomStates,
  rulesOf,
  sharedWords,
  stayAt,
  staysOf,
  stayText,
  towerOf,
  whereLine,
} from "./hotel";

const rooms = (...floors: [string, number, [string, string][]][]): Row[] =>
  floors.flatMap(([floor, level, list]) => [
    { part: "floor", props: { id: floor, level, primary_label: "Floor" }, links: { building: "B" } },
    ...list.flatMap(([number, zone]) => [
      { part: "zone", props: { id: zone }, links: { floor } },
      { part: "room", props: { id: `R${number}`, number, name: `Room ${number}`, primary_label: "GuestRoom", stays_until: "2026-10-31" }, links: { zone } },
    ]),
  ]);

const campus: Row[] = [
  { part: "building", props: { id: "B" }, links: {} },
  { part: "room", props: { id: "BALL", primary_label: "Room" }, links: { zone: "Z-BALL" } },
  ...rooms(
    ["L05", 5, [["502", "Z502"], ["501", "Z501"]]],
    ["L06", 6, [["601", "Z601"], ["602", "Z602"]]],
  ),
];

const tower = towerOf({ rows: campus });

describe("towerOf", () => {
  it("puts each guest room on its zone's floor, floors from the top, rooms by number, and finds the last day", () => {
    expect(tower.floors).toEqual([6, 5]);
    expect(tower.perFloor).toBe(2);
    expect(tower.lastDay).toBe("2026-10-31");
    expect(tower.rooms.filter((r) => r.floor === 5).map((r) => [r.number, r.n])).toEqual([
      ["501", 1],
      ["502", 2],
    ]);
  });

  it("leaves the ballroom and other rooms out, and fails on a room with no floor", () => {
    expect(tower.rooms).toHaveLength(4);
    expect(() => towerOf({ rows: [{ part: "room", props: { id: "R1", number: "1", primary_label: "GuestRoom" }, links: { zone: "Z9" } }] })).toThrow(/no number, zone or floor/);
    expect(() => towerOf({ rows: [] })).toThrow(/no guest rooms/);
  });
});

const stays = staysOf({
  rows: [
    { space: "R501", starts_at: "2026-10-31T00:00:00", ends_at: "2026-10-31T12:00:00", state: "rented" },
    { space: "R501", starts_at: "2026-10-31T12:00:00", ends_at: "2026-10-31T15:00:00", state: "arrival" },
    { space: "R501", starts_at: "2026-10-31T15:00:00", ends_at: "2026-11-01T00:00:00", state: "rented" },
    { space: "R502", starts_at: "2026-10-31T00:00:00", ends_at: "2026-11-01T00:00:00", state: "vacant" },
    { space: "R601", starts_at: "2026-10-31T00:00:00", ends_at: "2026-11-01T00:00:00", state: "out_of_order" },
    { space: "R602", starts_at: "2026-10-31T00:00:00", ends_at: "2026-11-01T00:00:00", state: "booked" },
  ],
});

describe("stays and states", () => {
  it("reads a stay at an instant, the end of an interval not being part of it, and skips other kinds of interval", () => {
    expect(stayAt(stays.get("R501"), "2026-10-31T11:00:00")).toBe("rented");
    expect(stayAt(stays.get("R501"), "2026-10-31T12:00:00")).toBe("arrival");
    expect(stayAt(stays.get("R501"), "2026-10-31T15:00:00")).toBe("rented");
    expect(stayAt(stays.get("R602"), "2026-10-31T11:00:00")).toBeNull();
    expect(stayAt(undefined, "2026-10-31T11:00:00")).toBeNull();
    expect(() => staysOf({ rows: [{ space: 1 }] })).toThrow();
  });

  const findings = findingsOf({
    rows: [
      { id: "f1", rule: "guest_room_rented_setback", status: "open", first_seen: "2026-10-31T18:00:00+03:00[Asia/Qatar]", last_seen: "2026-10-31T19:00:00+03:00[Asia/Qatar]", zone: "Z501", room: "Room 501", card: "C1" },
      { id: "f2", rule: "guest_room_humidity_high", status: "resolved", first_seen: "2026-10-30T18:00:00+03:00[Asia/Qatar]", last_seen: "2026-10-30T20:00:00+03:00[Asia/Qatar]", zone: "Z502", room: "Room 502", card: "C2" },
    ],
  });

  it("names each room's state at the hour: guest out only where a finding of the rented rule runs", () => {
    const evening = roomStates(tower, stays, findings, hourKey("2026-10-31", 20));
    expect(Object.fromEntries(evening)).toEqual({ R501: "out", R502: "unrented", R601: "ooo", R602: null });
    const noon = roomStates(tower, stays, findings, hourKey("2026-10-31", 12));
    expect(noon.get("R501")).toBe("arrival");
    expect(roomStates(tower, stays, findings, hourKey("2026-10-31", 9)).get("R501")).toBe("rented");
  });

  it("reads guest out from the room's occupancy sensor where a reading covers the hour, whatever the findings say", () => {
    const sensed = readingsOf({
      start: "2026-10-31T19:00:00+03:00",
      hours: 2,
      step: "PT1H",
      streams: { "Z501.OCC": [0.5, 0], "Z502.OCC": [0, 0] },
    });
    // 19:00: someone was in the room for half the hour, so the guest is in, even with the finding running.
    expect(roomStates(tower, stays, findings, hourKey("2026-10-31", 19), sensed).get("R501")).toBe("rented");
    // 20:00: empty all hour, so the guest is out.
    expect(roomStates(tower, stays, findings, hourKey("2026-10-31", 20), sensed).get("R501")).toBe("out");
    // An unrented room stays unrented whatever its sensor reads; an hour without a reading falls back to the finding.
    expect(roomStates(tower, stays, findings, hourKey("2026-10-31", 20), sensed).get("R502")).toBe("unrented");
    expect(occupiedAt(sensed, "Z501", hourKey("2026-10-31", 22))).toBeNull();
  });

  it("counts the states, the rooms without one, and the rented share from them", () => {
    const counts = countsOf(roomStates(tower, stays, findings, hourKey("2026-10-31", 20)));
    expect(counts.byState).toEqual({ rented: 0, out: 1, arrival: 0, unrented: 1, ooo: 1 });
    expect(counts).toMatchObject({ unknown: 1, total: 4, rented: 1, share: 25 });
    expect(countsOf(new Map()).share).toBe(0);
  });

  it("keeps a finding running while it is open and until its last hour when it is not", () => {
    const [open, ended] = findings;
    expect(open && covers(open, "2026-11-02T00:00:00")).toBe(true);
    expect(ended && covers(ended, "2026-10-30T20:00:00")).toBe(true);
    expect(ended && covers(ended, "2026-10-30T21:00:00")).toBe(false);
    expect(ended && covers(ended, "2026-10-30T17:00:00")).toBe(false);
  });

  it("groups a card's rooms and notes which still have an open finding", () => {
    const more = findingsOf({
      rows: [
        { id: "a", rule: "r", status: "resolved", first_seen: "2026-10-01T00:00:00", last_seen: "2026-10-01T01:00:00", zone: "Z501", card: "C" },
        { id: "b", rule: "r", status: "open", first_seen: "2026-10-02T00:00:00", last_seen: "2026-10-02T01:00:00", zone: "Z501", card: "C" },
        { id: "c", rule: "r", status: "resolved", first_seen: "2026-10-02T00:00:00", last_seen: "2026-10-02T01:00:00", zone: "Z502", card: "C" },
        { id: "d", rule: "r", status: "open", first_seen: "2026-10-02T00:00:00", last_seen: "2026-10-02T01:00:00", zone: "Z502", card: null },
      ],
    });
    expect([...(roomsOfCards(more).get("C") ?? [])]).toEqual([
      ["Z501", true],
      ["Z502", false],
    ]);
  });

  it("reads a stay as a line", () => {
    expect(stayText(undefined)).toBe("No stay on this night.");
    expect(stayText({ status: "rented", arrive: "2026-10-29", depart: "2026-11-01", nights: 3, guests: 2 })).toBe("Stay 29 Oct to 1 Nov, 3 nights, 2 guests");
    expect(stayText({ status: "out_of_order", arrive: "2026-10-30", depart: "2026-10-31", nights: 1, guests: null })).toBe("Out of order 30 Oct to 31 Oct, 1 night");
    expect(() => stayText({ status: "rented" })).toThrow();
  });

  it("reads the store's date-times as the hotel's local clock", () => {
    expect(localOf("2026-09-28T15:30+03:00[Asia/Qatar]")).toBe("2026-09-28T15:30:00");
    expect(localOf("2026-08-27T10:00:00+03:00[Asia/Qatar]")).toBe("2026-08-27T10:00:00");
    expect(() => localOf("tomorrow")).toThrow();
  });
});

const readings = readingsOf({
  start: "2026-10-30T22:00:00+03:00",
  hours: 4,
  step: "PT1H",
  streams: { "Z501.ZN_T": [21, 22, 23, 24.5], "Z501.ZN_RH": [50, 61, 66, null], "Z502.ZN_T": [20, 20, 20, 20], "Z502.ZN_RH": [70, 70, 70, 70] },
});

describe("readings", () => {
  it("reads a room's temperature and humidity at an hour, and nothing outside the days it covers", () => {
    expect(readingAt(readings, "Z501", "2026-10-31T00:00:00")).toEqual({ temp: 23, rh: 66 });
    expect(readingAt(readings, "Z501", "2026-10-31T01:00:00")).toEqual({ temp: 24.5, rh: null });
    expect(readingAt(readings, "Z501", "2026-10-31T02:00:00")).toEqual({ temp: null, rh: null });
    expect(readingAt(readings, "Z999", "2026-10-31T00:00:00")).toEqual({ temp: null, rh: null });
    expect(readingsSpan(readings)).toEqual({ first: "2026-10-30T22:00:00", last: "2026-10-31T01:00:00" });
  });

  it("marks the rooms strictly above a limit at the hour, the limit itself not counting", () => {
    expect([...aboveLimit(tower, readings, "2026-10-31T00:00:00", 70)]).toEqual([]);
    expect([...aboveLimit(tower, readings, "2026-10-31T00:00:00", 66)]).toEqual(["R502"]);
    expect([...aboveLimit(tower, readings, "2026-10-31T00:00:00", 65)].sort()).toEqual(["R501", "R502"]);
    expect([...aboveLimit(tower, readings, "2026-10-30T23:00:00", 60)].sort()).toEqual(["R501", "R502"]);
    expect([...aboveLimit(tower, readings, "2026-10-30T22:00:00", 60)]).toEqual(["R502"]);
  });

  it("refuses a file that is not one reading per hour", () => {
    expect(() => readingsOf({ start: "2026-10-30T22:00:00+03:00", hours: 3, step: "PT1H", streams: { "Z.ZN_T": [1] } })).toThrow(/one reading per hour/);
    expect(() => readingsOf({ start: "2026-10-30T22:00:00+03:00", hours: 3, step: "PT30M", streams: {} })).toThrow(/one hour/);
  });
});

const guest = { humidity_alarm_pct: 65, humidity_persistence_min: 240, pre_arrival_min: 60, rented_rise_k: 2.2222222222222223, setback_min: 20, unrented_setpoint_c: 26.666666666666664 };
const rules = rulesOf({
  rows: [
    { props: { id: "guest_room_humidity_high", thresholds: JSON.stringify({ guest_room: guest }) } },
    { props: { id: "guest_room_rented_setback", source: "ASHRAE 90.1-2019 addendum bk (a reference standard, not local law)", thresholds: JSON.stringify({ guest_room: guest }) } },
    { props: { id: "other", thresholds: "{}" } },
  ],
});

describe("the rules", () => {
  it("reads the humidity limit and the room rules' numbers from the rules' thresholds", () => {
    expect(rules).toMatchObject({ humidityLimit: 65, humidityMinutes: 240, riseK: 2.2222222222222223, setbackMinutes: 20, unrentedC: 26.666666666666664, preArrivalMinutes: 60 });
    expect(() => rulesOf({ rows: [] })).toThrow(/missing/);
    expect(() => rulesOf({ rows: [{ props: { id: "guest_room_humidity_high", thresholds: "{\"guest_room\":{}}" } }, { props: { id: "guest_room_rented_setback" } }] })).toThrow();
  });

  it("explains the two rules in the standard's words, with the stored numbers in both scales", () => {
    const words = explainRules(rules);
    expect(words.reference).toBe("Follows the ASHRAE 90.1-2019 guest-room rule (addendum bk). It is a reference standard, not local law.");
    expect(words.rented).toBe("Rented and empty: the cooling set point rises at least 4 °F (about 2.2 K) within 20 minutes of the guest leaving.");
    expect(words.unrented).toContain("80 °F (26.7 °C) or higher within 20 minutes");
    expect(words.back).toContain("up to 60 minutes before a planned arrival");
    expect(words.limit).toContain("above 65 % for 4 hours or more");
    expect(Object.values(words).join(" ")).not.toMatch(/setback|verified|proven/i);
  });
});

const card = (where: Partial<InboxCard["where"]>): InboxCard => ({ where: { site: null, building: null, zone: null, unit: null, meter: null, zones: [], ...where } }) as InboxCard;

describe("a card in words", () => {
  it("says the floors, joined when they run on", () => {
    expect(floorsWords(["L05", "L06"], tower)).toBe("levels 5 and 6");
    expect(floorsWords(["L06"], tower)).toBe("level 6");
    expect(floorsWords(["nope"], tower)).toBe("");
    const tall: Tower = { ...tower, rooms: [3, 4, 5, 6].map((l) => ({ ...(tower.rooms[0] ?? ({} as never)), floor: l, floorId: `L${String(l)}` })) };
    expect(floorsWords(["L3", "L4", "L5", "L6"], tall)).toBe("levels 3 to 6");
  });

  it("says what the rooms share: floors in words, other things by kind, nothing when the graph found nothing", () => {
    expect(sharedWords(card({ shared: ["L05", "L06"] }), tower)).toBe("levels 5 and 6");
    expect(sharedWords(card({ shared: ["L05", "RISER-E"] }), tower, new Map([["RISER-E", "Collection"]]))).toBe("level 5, chilled-water riser RISER-E");
    expect(sharedWords(card({ shared: [] }), tower)).toBeNull();
    expect(sharedWords(card({}), tower)).toBeNull();
  });

  it("says where in a line: the store's place, the rooms, how many are open, and a few names", () => {
    expect(whereLine(card({ place: "Levels 8–9", rooms: 23, rooms_open: 15, room_names: ["Room 805", "Room 806"] }))).toEqual({
      place: "Levels 8–9",
      rooms: "23 rooms, 15 open now",
      names: "Room 805, Room 806, and 21 more",
    });
    expect(whereLine(card({ rooms: 1, rooms_open: 1, room_names: ["Room 1005"] }))).toEqual({ place: "", rooms: "1 room", names: "Room 1005" });
    expect(whereLine(card({ place: "Ballroom" }))).toEqual({ place: "Ballroom", rooms: null, names: null });
  });
});

describe("the tower's floor bands", () => {
  const byCard = new Map([
    ["humid", new Map([["Z801", true], ["Z901", true], ["Z1001", false]])],
    ["out", new Map([["Z901", true], ["Z1801", true]])],
  ]);
  const floorOf = (zone: string): number | undefined => ({ Z801: 8, Z901: 9, Z1001: 10, Z1801: 18 })[zone];
  const cards = [
    { id: "humid", tone: "fault" },
    { id: "out", tone: "warn" },
  ];

  it("bands every floor with an open room of a card, and never paints over the worst tone", () => {
    const bands = floorBands(cards, byCard, floorOf, null, "fault");
    expect([...bands].sort(([a], [b]) => a - b)).toEqual([
      [8, "fault"],
      [9, "fault"],
      [18, "warn"],
    ]);
  });

  it("bands only the picked card's floors", () => {
    expect([...floorBands(cards, byCard, floorOf, "out", "fault")].sort(([a], [b]) => a - b)).toEqual([
      [9, "warn"],
      [18, "warn"],
    ]);
    expect(floorBands(cards, byCard, floorOf, "gone", "fault").size).toBe(0);
  });
});
