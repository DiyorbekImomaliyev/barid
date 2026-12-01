/**
 * SAMPLE DATA. The campus store has no hotel, so Tonight runs on a 300-key tower generated here and served by the
 * fixture source as the `hotel` field. The room states and the rules (H1, H2, H3, H7) follow common hotel practice;
 * the rented share (71 %) is about the 2025 Doha average. Nothing here is measured.
 */

import { FLOORS, PER_FLOOR, type Hotel, type HotelFinding, type HotelRoom, type HotelRule, type RoomState } from "@/data/hotel";

function prng(seed: number) {
  let a = seed;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const roomId = (floor: number, n: number) => `${String(floor)}${String(n).padStart(2, "0")}`;
const r1 = (v: number) => Math.round(v * 2) / 2;

let cache: Hotel | null = null;

export function sampleHotel(): Hotel {
  if (cache) return cache;
  const rnd = prng(20251230);
  const pick = (lo: number, hi: number) => lo + rnd() * (hi - lo);
  const forced = new Map<string, { state: RoomState; rule: HotelRule | null }>();
  // H1: the north wing of floor 10 and four rooms on 11 were not set back after the group checked out.
  for (let n = 11; n <= 20; n++) forced.set(roomId(10, n), { state: "unrented", rule: "H1" });
  for (let n = 15; n <= 18; n++) forced.set(roomId(11, n), { state: "unrented", rule: "H1" });
  // H2: guests out for more than 20 minutes, setpoint unchanged.
  for (const [f, n] of [
    [5, 7],
    [7, 3],
    [12, 9],
    [12, 10],
    [14, 16],
    [16, 2],
  ] as const)
    forced.set(roomId(f, n), { state: "out", rule: "H2" });
  // H7: two empty rooms set back too far; humidity above 65\u00a0%.
  forced.set(roomId(15, 3), { state: "unrented", rule: "H7" });
  forced.set(roomId(15, 4), { state: "unrented", rule: "H7" });
  for (const [f, n] of [
    [6, 1],
    [6, 2],
    [13, 19],
    [13, 20],
  ] as const)
    forced.set(roomId(f, n), { state: "ooo", rule: null });

  const free: string[] = [];
  for (const f of FLOORS) for (let n = 1; n <= PER_FLOOR; n++) if (!forced.has(roomId(f, n))) free.push(roomId(f, n));
  // Shuffle the free rooms once, then deal states so the totals match: 213 rented, 4 out of order.
  for (let i = free.length - 1; i > 0; i--) {
    const j = Math.floor(rnd() * (i + 1));
    [free[i], free[j]] = [free[j] ?? "", free[i] ?? ""];
  }
  const RENTED = 213;
  const unrentedLeft = FLOORS.length * PER_FLOOR - RENTED - 4 - 16;
  const dealt = new Map<string, RoomState>();
  free.forEach((id, i) => {
    dealt.set(id, i < unrentedLeft ? "unrented" : i < unrentedLeft + 7 ? "arrival" : i < unrentedLeft + 7 + 38 ? "out" : "occupied");
  });

  const rooms: HotelRoom[] = [];
  for (const floor of FLOORS) {
    for (let n = 1; n <= PER_FLOOR; n++) {
      const id = roomId(floor, n);
      const f = forced.get(id);
      const state = f?.state ?? dealt.get(id) ?? "occupied";
      const rule = f?.rule ?? null;
      let setpoint: number, valve: number, rh: number, since: string;
      if (rule === "H1") {
        setpoint = 22;
        valve = Math.round(pick(32, 62));
        rh = Math.round(pick(50, 57));
        since = "unrented since 11:00";
      } else if (rule === "H7") {
        setpoint = 28;
        valve = 0;
        rh = Math.round(pick(66, 69));
        since = "unrented since 27 Dec";
      } else if (rule === "H2") {
        setpoint = r1(pick(21, 23));
        valve = Math.round(pick(40, 70));
        rh = Math.round(pick(46, 54));
        since = `guest out since ${String(19 + Math.floor(rnd() * 2))}:${String(Math.floor(rnd() * 6) * 10).padStart(2, "0")}`;
      } else if (state === "occupied") {
        setpoint = r1(pick(21, 24));
        valve = Math.round(pick(18, 65));
        rh = Math.round(pick(44, 55));
        since = "guest in";
      } else if (state === "out") {
        setpoint = r1(pick(24.5, 26));
        valve = Math.round(pick(0, 12));
        rh = Math.round(pick(48, 57));
        since = "guest out, set back";
      } else if (state === "arrival") {
        setpoint = 26;
        valve = Math.round(pick(0, 8));
        rh = Math.round(pick(50, 58));
        since = "arrival after 23:00";
      } else if (state === "ooo") {
        setpoint = 27;
        valve = 0;
        rh = Math.round(pick(54, 60));
        since = "out of order";
      } else {
        setpoint = r1(pick(26, 27.5));
        valve = Math.round(pick(0, 8));
        rh = Math.round(pick(52, 60));
        since = "unrented, set back";
      }
      const temp = Math.round((setpoint + pick(-0.4, 0.9)) * 10) / 10;
      rooms.push({ id, floor, n, state, since, setpoint, temp, valve, rh, rule });
    }
  }

  const of = (rule: HotelRule) => rooms.filter((r) => r.rule === rule);
  const floorsOf = (rs: HotelRoom[]) => [...new Set(rs.map((r) => r.floor))].sort((a, b) => b - a);
  // Floors in words ("Floors 11 and 10"), matching the rack's "Floor" column.
  const floorWords = (fs: number[]) =>
    fs.length === 1
      ? `Floor ${String(fs[0])}`
      : `Floors ${fs
          .slice(0, -1)
          .map((f) => String(f))
          .join(", ")} and ${String(fs[fs.length - 1])}`;
  const h1 = of("H1");
  const h2 = of("H2");
  const h7 = of("H7");
  const findings: HotelFinding[] = [
    {
      id: "H1",
      rule: "H1",
      status: "waste",
      title: `${String(h1.length)} unrented rooms are cooled to 22\u00a0°C`,
      place: `${floorWords(floorsOf(h1))} · north side`,
      rooms: h1.map((r) => r.id),
      floors: floorsOf(h1),
      why: "Nobody has rented these rooms since check-out at 11:00, but their fan coils still hold 22\u00a0°C with the valve open.",
      guard: "Setback to 26\u00a0°C, never off. Humidity is capped at 60\u00a0%: a room above it stays in dehumidify mode.",
      guardShort: "Humidity held under 60\u00a0%",
      action: "Set back to 26\u00a0°C",
      done: `${String(h1.length)} rooms set back to 26\u00a0°C`,
    },
    {
      id: "H2",
      rule: "H2",
      status: "waste",
      title: `${String(h2.length)} rooms keep full cooling while the guest is out`,
      place: floorWords(floorsOf(h2)),
      rooms: h2.map((r) => r.id),
      floors: floorsOf(h2),
      why: "The key card has been out for more than 20 minutes and the setpoint has not moved. Follows the ASHRAE 90.1-2019 guest-room rule: at least 4\u00a0°F (about 2.2\u00a0K) higher within 20 minutes of the guest leaving.",
      guard: "Skipped for any room with an arrival in the next 60 minutes. The guest's own setpoint returns when the card goes back in.",
      guardShort: "Humidity guard on · skips arrivals",
      action: "Raise by 2.5\u00a0°C",
      done: `${String(h2.length)} rooms raised by 2.5\u00a0°C`,
    },
    {
      id: "H3",
      rule: "H3",
      status: "waste",
      title: "The ballroom air unit runs with no event",
      place: "Level 1 · Ballroom",
      rooms: [],
      floors: [],
      why: "The event board has nothing in the ballroom until 08:00 tomorrow, but its air unit has run with the cooling valve open since 18:00.",
      guard: "Barid starts it again 2 hours before the next event.",
      guardShort: "Restarts 2\u00a0h before an event",
      action: "Stop until 06:00",
      done: "Ballroom unit stopped until 06:00",
    },
    {
      id: "H7",
      rule: "H7",
      status: "fault",
      title: `${String(h7.length)} empty rooms are too humid`,
      place: `${floorWords(floorsOf(h7))} · rooms ${h7.map((r) => r.id).join(" and ")}`,
      rooms: h7.map((r) => r.id),
      floors: floorsOf(h7),
      why: "Set back to 28\u00a0°C for three days, the rooms have stayed above 65\u00a0% humidity for more than 4 hours. That is a mould risk.",
      guard: "This rule protects the others: Barid never deepens a setback past it.",
      guardShort: "Humidity guard",
      action: "Bring back to 25\u00a0°C",
      done: "2 rooms brought back to 25\u00a0°C",
    },
  ];
  cache = {
    floors: FLOORS,
    rooms,
    findings,
    rented: rooms.filter((r) => r.state === "occupied" || r.state === "out" || r.state === "arrival").length,
    now: "2025-12-30T22:00:00+03:00",
  };
  return cache;
}
