import { readFileSync } from "node:fs";

/**
 * What the hotel's bundle on disk says about its rooms and cards, read independently of the page that must agree with
 * it: the stays, the findings on guest rooms, the cards and the readings, with the rules for a room's state written out
 * here from the standard's own terms (check-in at 15:00 and check-out at 12:00 unless the building says otherwise).
 */
const dir = new URL("../public/data/qa-doh-hotel/", import.meta.url);
const lines = (name: string): Record<string, unknown>[] =>
  readFileSync(new URL(name, dir), "utf8")
    .split("\n")
    .filter(Boolean)
    .map((l) => JSON.parse(l) as Record<string, unknown>);

interface Node {
  id: string;
  labels: string[];
  props: Record<string, unknown>;
}
interface Rel {
  s: string;
  t: string;
  type: string;
}

export type State = "rented" | "out" | "arrival" | "unrented" | "ooo";

export interface DiskCard {
  id: string;
  title: string;
  rank: number;
  state: string;
  open: boolean;
  /** Zones of the guest rooms its findings are on. */
  zones: string[];
  openZones: string[];
}

export interface Disk {
  rooms: { id: string; number: string; zone: string }[];
  lastDay: string;
  cards: DiskCard[];
  humidityLimit: number;
  riseK: number;
  setbackMinutes: number;
  unrentedC: number;
  statesAt: (hour: number) => Map<string, State>;
  counts: (hour: number) => Record<State, number>;
  readingAt: (zone: string, hour: number) => { temp: number; rh: number };
  /** Rooms whose humidity at the hour is strictly above the limit. */
  above: (hour: number, limit: number) => string[];
}

let cached: Disk | null = null;

const local = (v: unknown): string => String(v).slice(0, 16);

export function disk(): Disk {
  if (cached) return cached;
  const nodes = lines("nodes.jsonl") as unknown as Node[];
  const rels = lines("rels.jsonl") as unknown as Rel[];
  const roomNodes = nodes.filter((n) => n.labels.includes("GuestRoom"));
  const zoneOf = new Map(rels.filter((r) => r.type === "HAS_ROOM").map((r) => [r.t, r.s]));
  const rooms = roomNodes.map((n) => ({ id: n.id, number: String(n.props.number), zone: zoneOf.get(n.id) ?? "" }));
  const lastDay = roomNodes.map((n) => String(n.props.stays_until)).sort().at(-1) ?? "";
  const building = nodes.find((n) => n.labels.includes("Building"));
  const checkIn = Number(building?.props.check_in_min ?? 900);
  const checkOut = Number(building?.props.check_out_min ?? 720);

  const roomOfStay = new Map(rels.filter((r) => r.type === "IN_ROOM").map((r) => [r.s, r.t]));
  const stays = nodes
    .filter((n) => n.labels.includes("RoomStay"))
    .map((n) => ({ room: roomOfStay.get(n.id) ?? "", arrive: String(n.props.arrive), depart: String(n.props.depart), status: String(n.props.status) }));
  const at = (day: string, minutes: number) => new Date(`${day}T00:00:00Z`).getTime() + minutes * 60_000;
  const nowMs = (hour: number) => at(lastDay, hour * 60);

  const findings = nodes.filter((n) => n.id.startsWith("guest_room_rented_setback:") && n.labels.includes("Finding"));
  const findingZone = new Map(rels.filter((r) => r.type === "ON").map((r) => [r.s, r.t]));
  const outAt = (hour: number): Set<string> => {
    const key = `${lastDay}T${String(hour).padStart(2, "0")}:00`;
    return new Set(
      findings
        .filter((f) => local(f.props.first_seen) <= key && (f.props.status === "open" || key <= local(f.props.last_seen)))
        .map((f) => findingZone.get(f.id) ?? ""),
    );
  };

  const file = JSON.parse(readFileSync(new URL("rooms.json", dir), "utf8")) as { start: string; streams: Record<string, (number | null)[]> };
  const startDay = file.start.slice(0, 10);
  const index = (hour: number) => Math.round((Date.parse(`${lastDay}T${String(hour).padStart(2, "0")}:00:00Z`) - Date.parse(`${startDay}T00:00:00Z`)) / 3_600_000);
  /** Was anyone in the room in that hour, by its occupancy sensor (the share of the hour it read occupied)? */
  const occupiedAt = (zone: string, hour: number): boolean | null => {
    const share = file.streams[`${zone}.OCC`]?.[index(hour)] ?? null;
    return share === null ? null : share > 0;
  };

  const statesAt = (hour: number) => {
    const now = nowMs(hour);
    const out = outAt(hour);
    const map = new Map<string, State>();
    for (const room of rooms) {
      const mine = stays.filter((s) => s.room === room.id);
      const rented = mine.find((s) => s.status === "rented" && at(s.arrive, checkIn) <= now && now < at(s.depart, checkOut));
      const ooo = mine.find((s) => s.status === "out_of_order" && at(s.arrive, 0) <= now && now < at(s.depart, 0));
      // A rented stay due today, not yet checked in: arriving (from midnight to check-in).
      const due = mine.find((s) => s.status === "rented" && s.arrive === lastDay && now < at(s.arrive, checkIn));
      // The sensor decides where it has a reading for the hour; a running finding of the rented rule otherwise.
      const occupied = occupiedAt(room.zone, hour);
      if (rented) map.set(room.id, (occupied === null ? out.has(room.zone) : !occupied) ? "out" : "rented");
      else if (ooo) map.set(room.id, "ooo");
      else if (due) map.set(room.id, "arrival");
      else map.set(room.id, "unrented");
    }
    return map;
  };
  const counts = (hour: number) => {
    const c: Record<State, number> = { rented: 0, out: 0, arrival: 0, unrented: 0, ooo: 0 };
    for (const s of statesAt(hour).values()) c[s] += 1;
    return c;
  };

  const covered = new Map<string, Set<string>>();
  for (const r of rels.filter((x) => x.type === "RAISED_FOR" || x.type === "COVERS")) covered.set(r.s, (covered.get(r.s) ?? new Set()).add(r.t));
  const finding = new Map(nodes.filter((n) => n.labels.includes("Finding")).map((n) => [n.id, n]));
  const roomZones = new Set(rooms.map((r) => r.zone));
  const cards: DiskCard[] = nodes
    .filter((n) => n.labels.includes("InboxItem"))
    .map((n) => {
      const fs = [...(covered.get(n.id) ?? [])].flatMap((id) => finding.get(id) ?? []);
      const zones = fs.map((f) => findingZone.get(f.id) ?? "").filter((z) => roomZones.has(z));
      const raised = rels.find((r) => r.type === "RAISED_FOR" && r.s === n.id);
      return {
        id: n.id,
        title: String(n.props.title),
        rank: Number(n.props.rank),
        state: String(n.props.state),
        open: raised ? finding.get(raised.t)?.props.status === "open" : false,
        zones: [...new Set(zones)],
        openZones: [...new Set(fs.filter((f) => f.props.status === "open").map((f) => findingZone.get(f.id) ?? "").filter((z) => roomZones.has(z)))],
      };
    })
    .sort((a, b) => a.rank - b.rank);

  const rule = nodes.find((n) => n.id === "guest_room_humidity_high");
  const g = (JSON.parse(String(rule?.props.thresholds)) as { guest_room: Record<string, number> }).guest_room;

  const readingAt = (zone: string, hour: number) => ({ temp: file.streams[`${zone}.ZN_T`]?.[index(hour)] ?? NaN, rh: file.streams[`${zone}.ZN_RH`]?.[index(hour)] ?? NaN });

  cached = {
    rooms,
    lastDay,
    cards,
    humidityLimit: g.humidity_alarm_pct ?? NaN,
    riseK: g.rented_rise_k ?? NaN,
    setbackMinutes: g.setback_min ?? NaN,
    unrentedC: g.unrented_setpoint_c ?? NaN,
    statesAt,
    counts,
    readingAt,
    above: (hour, limit) => rooms.filter((r) => readingAt(r.zone, hour).rh > limit).map((r) => r.id),
  };
  return cached;
}
