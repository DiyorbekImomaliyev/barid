import { useEffect, useMemo, useState } from "react";

import { openYourCopy, useYourCopy } from "@/data/commands";
import type { InboxCard } from "@/data/contract";
import { bundleFile } from "@/data/fields/bundle";
import { HOTEL_SITE, type HotelRoom, type RoomState, type Tower } from "@/data/hotel";
import type { Row, RunResult } from "@/relate/types";
import { dateFormat } from "@/lib/format";

/**
 * Tonight, read from the visitor's own copy of the hotel's graph and from its bundle:
 *
 * - the tower (`web_explore_campus`): floors, guest rooms and the zone each room's fan coil serves;
 * - each room's stay over the last day (`agent_expected_use`): rented, vacant, arriving, out of order;
 * - every finding on a guest room, with the card that holds it (`fdd_room_findings`);
 * - the guest-room rules and the numbers they carry (`web_explore_rules`);
 * - three days of temperature and humidity for every guest room: the bundle's `rooms.json`.
 *
 * The rows are shaped here and nowhere else; the view only draws. Times are the hotel's own clock, as local
 * `YYYY-MM-DDTHH:MM:SS` text, so no time zone is needed to compare them.
 */

const record = (value: unknown, what: string): Record<string, unknown> => {
  if (value === null || typeof value !== "object" || Array.isArray(value)) throw new Error(`${what} is not a map`);
  return value as Record<string, unknown>;
};

const text = (value: unknown): string | null => (typeof value === "string" ? value : null);

/** The local date and time of a store instant ("2026-10-31T20:00:00+03:00[Asia/Qatar]" reads "2026-10-31T20:00:00"). */
export function localOf(instant: string): string {
  const m = /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})(?::(\d{2}))?/.exec(instant);
  if (!m) throw new Error(`"${instant}" is not a date-time`);
  return `${m[1] ?? ""}:${m[2] ?? "00"}`;
}

/** The local hour text for a day and an hour of it. */
export const hourKey = (day: string, hour: number): string => `${day}T${String(hour).padStart(2, "0")}:00:00`;

const hoursBetween = (from: string, to: string): number => (Date.parse(`${to}Z`) - Date.parse(`${from}Z`)) / 3_600_000;

// --- The tower ----------------------------------------------------------------------------------------------------

/** `web_explore_campus`: the floors and guest rooms of the hotel, each room on the floor its zone belongs to. */
export function towerOf({ rows }: Pick<RunResult, "rows">): Tower {
  const levels = new Map<string, number>();
  const zoneFloor = new Map<string, string>();
  const found: { row: Row; props: Record<string, unknown> }[] = [];
  for (const row of rows) {
    const props = record(row.props, "a part's properties");
    const links = record(row.links, "a part's links");
    if (row.part === "floor" && typeof props.id === "string" && typeof props.level === "number") levels.set(props.id, props.level);
    else if (row.part === "zone" && typeof props.id === "string" && typeof links.floor === "string") zoneFloor.set(props.id, links.floor);
    else if (row.part === "room" && props.primary_label === "GuestRoom") found.push({ row, props });
  }
  const rooms: HotelRoom[] = [];
  let lastDay = "";
  for (const { row, props } of found) {
    const zone = text(record(row.links, "a room's links").zone);
    const floorId = zone ? zoneFloor.get(zone) : undefined;
    const floor = floorId ? levels.get(floorId) : undefined;
    if (typeof props.id !== "string" || typeof props.number !== "string" || !zone || !floorId || floor === undefined) {
      throw new Error("a guest room has no number, zone or floor");
    }
    rooms.push({ id: props.id, number: props.number, name: text(props.name) ?? `Room ${props.number}`, zone, floorId, floor, n: 0 });
    const until = text(props.stays_until);
    if (until && until > lastDay) lastDay = until;
  }
  if (rooms.length === 0) throw new Error("the hotel has no guest rooms");
  const byFloor = new Map<number, HotelRoom[]>();
  for (const room of rooms) byFloor.set(room.floor, [...(byFloor.get(room.floor) ?? []), room]);
  const ordered: HotelRoom[] = [];
  let perFloor = 0;
  for (const list of byFloor.values()) {
    list.sort((a, b) => a.number.localeCompare(b.number, undefined, { numeric: true }));
    perFloor = Math.max(perFloor, list.length);
    list.forEach((room, i) => ordered.push({ ...room, n: i + 1 }));
  }
  return { floors: [...byFloor.keys()].sort((a, b) => b - a), rooms: ordered, perFloor, lastDay };
}

// --- Stays and the state of a room -------------------------------------------------------------------------------

export interface Stay {
  from: string;
  to: string;
  state: "rented" | "arrival" | "vacant" | "out_of_order";
}

const STAY_STATES: ReadonlySet<string> = new Set(["rented", "arrival", "vacant", "out_of_order"]);

/** `agent_expected_use`: each room's intervals over the window. Intervals of other kinds (a class, a booking) are left out. */
export function staysOf({ rows }: Pick<RunResult, "rows">): Map<string, Stay[]> {
  const out = new Map<string, Stay[]>();
  for (const row of rows) {
    if (typeof row.space !== "string" || typeof row.starts_at !== "string" || typeof row.ends_at !== "string" || typeof row.state !== "string") {
      throw new Error("an expected-use row is not an interval");
    }
    if (!STAY_STATES.has(row.state)) continue;
    out.set(row.space, [...(out.get(row.space) ?? []), { from: row.starts_at, to: row.ends_at, state: row.state as Stay["state"] }]);
  }
  return out;
}

/** The stay a room is in at a local instant, or null when no interval covers it. */
export function stayAt(stays: readonly Stay[] | undefined, at: string): Stay["state"] | null {
  return stays?.find((s) => s.from <= at && at < s.to)?.state ?? null;
}

export interface Finding {
  id: string;
  rule: string;
  /** Local date-time of the first and the last episode. */
  from: string;
  to: string;
  open: boolean;
  zone: string;
  room: string;
  card: string | null;
}

/** `fdd_room_findings`: every finding on a guest room, with the card that holds it. */
export function findingsOf({ rows }: Pick<RunResult, "rows">): Finding[] {
  return rows.map((row) => {
    if (typeof row.id !== "string" || typeof row.rule !== "string" || typeof row.zone !== "string" || typeof row.first_seen !== "string") {
      throw new Error("a room finding has no id, rule, zone or start");
    }
    return {
      id: row.id,
      rule: row.rule,
      from: localOf(row.first_seen),
      to: localOf(typeof row.last_seen === "string" ? row.last_seen : row.first_seen),
      open: row.status === "open",
      zone: row.zone,
      room: text(row.room) ?? row.zone,
      card: text(row.card),
    };
  });
}

/** The rule that finds a rented room still fully cooled after the guest left. */
export const GUEST_OUT_RULE = "guest_room_rented_setback";

/** A finding covers an instant while it runs: from its start to its end, or on while it is open. */
export const covers = (f: Finding, at: string): boolean => f.from <= at && (f.open || at <= f.to);

/**
 * The state of every room at a local instant; a room with no interval has none (null). A rented room's guest is out
 * when its occupancy sensor read empty for the whole hour; where no sensor reading covers the hour, a running finding
 * of the rented rule says so instead.
 */
export function roomStates(
  tower: Tower,
  stays: ReadonlyMap<string, Stay[]>,
  findings: readonly Finding[],
  at: string,
  readings?: Readings,
): Map<string, RoomState | null> {
  const flagged = new Set(findings.filter((f) => f.rule === GUEST_OUT_RULE && covers(f, at)).map((f) => f.zone));
  const isOut = (zone: string): boolean => {
    const occupied = readings ? occupiedAt(readings, zone, at) : null;
    return occupied === null ? flagged.has(zone) : !occupied;
  };
  return new Map(
    tower.rooms.map((room): [string, RoomState | null] => {
      const stay = stayAt(stays.get(room.id), at);
      if (stay === null) return [room.id, null];
      if (stay === "rented") return [room.id, isOut(room.zone) ? "out" : "rented"];
      if (stay === "vacant") return [room.id, "unrented"];
      if (stay === "arrival") return [room.id, "arrival"];
      return [room.id, "ooo"];
    }),
  );
}

const dayWords = (day: string): string => dateFormat({ day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(`${day}T12:00:00Z`));

/** `agent_room_stays`, one row, as a line: "Stay 29 Oct to 1 Nov, 3 nights, 2 guests". No row reads "No stay on this night." */
export function stayText(row: Row | undefined): string {
  if (!row) return "No stay on this night.";
  const { status, arrive, depart, nights, guests } = row;
  if (typeof arrive !== "string" || typeof depart !== "string" || typeof nights !== "number") throw new Error("a stay row has no dates or nights");
  const count = typeof guests === "number" ? `, ${String(guests)} ${guests === 1 ? "guest" : "guests"}` : "";
  return `${status === "out_of_order" ? "Out of order" : "Stay"} ${dayWords(arrive)} to ${dayWords(depart)}, ${String(nights)} ${nights === 1 ? "night" : "nights"}${count}`;
}

export interface Counts {
  byState: Record<RoomState, number>;
  /** Rooms with no stay for the hour. */
  unknown: number;
  total: number;
  /** Rooms rented (guest in or out). */
  rented: number;
  /** Rented rooms over every room, 0 to 100, to one decimal. */
  share: number;
}

export function countsOf(states: ReadonlyMap<string, RoomState | null>): Counts {
  const byState: Record<RoomState, number> = { rented: 0, out: 0, arrival: 0, unrented: 0, ooo: 0 };
  let unknown = 0;
  for (const state of states.values()) {
    if (state === null) unknown += 1;
    else byState[state] += 1;
  }
  const total = states.size;
  const rented = byState.rented + byState.out;
  return { byState, unknown, total, rented, share: total ? Math.round((rented / total) * 1000) / 10 : 0 };
}

// --- Readings -----------------------------------------------------------------------------------------------------

export interface Readings {
  /** Local date-time of the first hour. */
  start: string;
  hours: number;
  temp: ReadonlyMap<string, readonly (number | null)[]>;
  rh: ReadonlyMap<string, readonly (number | null)[]>;
  /** The share of each hour the room's occupancy sensor read occupied (0 to 1); empty where none is recorded. */
  occ: ReadonlyMap<string, readonly (number | null)[]>;
}

const isReading = (v: unknown): v is number | null => v === null || (typeof v === "number" && Number.isFinite(v));

/** `rooms.json`: temperature (`ZN_T`), humidity (`ZN_RH`) and occupancy (`OCC`) of every guest room, hour by hour, named after the zone. */
export function readingsOf(json: unknown): Readings {
  const file = record(json, "rooms.json");
  const { start, hours, step } = file;
  if (typeof start !== "string" || Number.isNaN(Date.parse(start))) throw new Error("rooms.json has no start instant");
  if (typeof hours !== "number" || !Number.isInteger(hours) || hours < 1) throw new Error("rooms.json has no hour count");
  if (step !== "PT1H") throw new Error("rooms.json does not step by one hour");
  const temp = new Map<string, readonly (number | null)[]>();
  const rh = new Map<string, readonly (number | null)[]>();
  const occ = new Map<string, readonly (number | null)[]>();
  for (const [id, values] of Object.entries(record(file.streams, "rooms.json streams"))) {
    if (!Array.isArray(values) || values.length !== hours || !values.every(isReading)) throw new Error(`stream ${id} does not have one reading per hour`);
    const [zone, kind] = id.split(".");
    if (!zone) continue;
    if (kind === "ZN_T") temp.set(zone, values);
    else if (kind === "ZN_RH") rh.set(zone, values);
    else if (kind === "OCC") occ.set(zone, values);
  }
  return { start: localOf(start), hours, temp, rh, occ };
}

/** The first and the last hour the readings cover, as local text. */
export function readingsSpan(r: Readings): { first: string; last: string } {
  const last = new Date(Date.parse(`${r.start}Z`) + (r.hours - 1) * 3_600_000).toISOString().slice(0, 19);
  return { first: r.start, last };
}

/** A room's temperature and humidity at a local hour; null for an hour the readings do not cover. */
export function readingAt(r: Readings, zone: string, at: string): { temp: number | null; rh: number | null } {
  const i = hoursBetween(r.start, at);
  if (!Number.isInteger(i) || i < 0 || i >= r.hours) return { temp: null, rh: null };
  return { temp: r.temp.get(zone)?.[i] ?? null, rh: r.rh.get(zone)?.[i] ?? null };
}

/** Was anyone in the room in the hour at `at`, by its occupancy sensor? Null where no reading covers the hour. */
export function occupiedAt(r: Readings, zone: string, at: string): boolean | null {
  const i = hoursBetween(r.start, at);
  const share = Number.isInteger(i) && i >= 0 && i < r.hours ? (r.occ.get(zone)?.[i] ?? null) : null;
  return share === null ? null : share > 0;
}

/** Rooms above a humidity limit at an hour (strictly above), by room id. */
export function aboveLimit(tower: Tower, r: Readings, at: string, limit: number): Set<string> {
  return new Set(tower.rooms.filter((room) => (readingAt(r, room.zone, at).rh ?? -Infinity) > limit).map((room) => room.id));
}

// --- The rules ---------------------------------------------------------------------------------------------------

export interface GuestRules {
  /** The relative humidity (%) above which the stored rule raises a finding. */
  humidityLimit: number;
  /** Minutes the humidity must stay above the limit. */
  humidityMinutes: number;
  /** How far the set point of a rented room must rise when the guest leaves, in kelvin. */
  riseK: number;
  /** Minutes the rise may take. */
  setbackMinutes: number;
  /** The set point (°C) an unrented, empty room goes to. */
  unrentedC: number;
  /** Minutes before an arrival the set point may come back. */
  preArrivalMinutes: number;
  /** What the rule's own source says about the standard. */
  source: string;
}

function num(value: unknown, what: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) throw new Error(`${what} is not a number`);
  return value;
}

/** `web_explore_rules`: the numbers the guest-room rules carry. */
export function rulesOf({ rows }: Pick<RunResult, "rows">): GuestRules {
  const rules = new Map(rows.map((row) => [text(record(row.props, "a rule").id), record(row.props, "a rule")]));
  const humidity = rules.get("guest_room_humidity_high");
  const rented = rules.get("guest_room_rented_setback");
  if (!humidity || !rented) throw new Error("the guest-room rules are missing");
  const read = (rule: Record<string, unknown>) => {
    const thresholds = typeof rule.thresholds === "string" ? (JSON.parse(rule.thresholds) as unknown) : rule.thresholds;
    return record(record(thresholds, "a rule's thresholds").guest_room, "the guest-room thresholds");
  };
  const g = read(humidity);
  return {
    humidityLimit: num(g.humidity_alarm_pct, "the humidity limit"),
    humidityMinutes: num(g.humidity_persistence_min, "the humidity time"),
    riseK: num(g.rented_rise_k, "the rented rise"),
    setbackMinutes: num(g.setback_min, "the rise time"),
    unrentedC: num(g.unrented_setpoint_c, "the unrented set point"),
    preArrivalMinutes: num(g.pre_arrival_min, "the arrival lead"),
    source: text(rented.source) ?? "",
  };
}

const oneDecimal = (v: number): string => (Math.round(v * 10) / 10).toString();

/**
 * The two room rules in the plain words of ASHRAE 90.1-2019 addendum bk, every figure read from the rules' own
 * numbers: kelvin and degrees Celsius are shown beside the degrees Fahrenheit the standard states.
 */
export function explainRules(r: GuestRules): { reference: string; rented: string; unrented: string; back: string; dehumidify: string; limit: string } {
  const riseF = Math.round(r.riseK * 1.8);
  const unrentedF = Math.round(r.unrentedC * 1.8 + 32);
  return {
    reference: "Follows the ASHRAE 90.1-2019 guest-room rule (addendum bk). It is a reference standard, not local law.",
    rented: `Rented and empty: the cooling set point rises at least ${String(riseF)} °F (about ${oneDecimal(r.riseK)} K) within ${String(r.setbackMinutes)} minutes of the guest leaving.`,
    unrented: `Unrented and empty: the set point goes to ${String(unrentedF)} °F (${oneDecimal(r.unrentedC)} °C) or higher within ${String(r.setbackMinutes)} minutes once the hotel's system shows the room unrented.`,
    back: `The set point comes back when someone is sensed in the room, or up to ${String(r.preArrivalMinutes)} minutes before a planned arrival.`,
    dehumidify: "A room may keep dehumidifying while it is empty.",
    limit: `Humidity is watched apart from these two: Barid raises a finding when a room stays above ${String(r.humidityLimit)} % for ${String(r.humidityMinutes / 60)} hours or more. This limit is Barid's own proposal, not taken from a standard.`,
  };
}

// --- The cards ------------------------------------------------------------------------------------------------------

/** The rooms of each card, by card id, from the findings that card holds. A room with an open finding counts as open. */
export function roomsOfCards(findings: readonly Finding[]): Map<string, Map<string, boolean>> {
  const out = new Map<string, Map<string, boolean>>();
  for (const f of findings) {
    if (!f.card) continue;
    const rooms = out.get(f.card) ?? new Map<string, boolean>();
    rooms.set(f.zone, (rooms.get(f.zone) ?? false) || f.open);
    out.set(f.card, rooms);
  }
  return out;
}

/**
 * The floors the tower bands: every floor where one of these cards has a room with an open finding, in the card's
 * tone (the `worst` tone is never painted over). With a card picked the bands are that card's alone, so the tower
 * answers "where is this one?".
 */
export function floorBands<S>(
  cards: readonly { id: string; tone: S }[],
  byCard: ReadonlyMap<string, ReadonlyMap<string, boolean>>,
  floorOf: (zone: string) => number | undefined,
  picked: string | null,
  worst: S,
): Map<number, S> {
  const out = new Map<number, S>();
  for (const card of picked === null ? cards : cards.filter((c) => c.id === picked)) {
    for (const [zone, open] of byCard.get(card.id) ?? []) {
      const level = open ? floorOf(zone) : undefined;
      if (level !== undefined && out.get(level) !== worst) out.set(level, card.tone);
    }
  }
  return out;
}

/** "levels 8 and 9", "level 12" or "levels 18 to 23": a card's floors in words, from the levels the tower gives them. */
export function floorsWords(floorIds: readonly string[], tower: Tower): string {
  const byId = new Map(tower.rooms.map((r) => [r.floorId, r.floor]));
  const levels = floorIds.flatMap((id) => byId.get(id) ?? []).sort((a, b) => a - b);
  if (levels.length === 0) return "";
  if (levels.length === 1) return `level ${String(levels[0])}`;
  const consecutive = levels.every((l, i) => i === 0 || l === (levels[i - 1] ?? 0) + 1);
  if (consecutive && levels.length > 2) return `levels ${String(levels[0])} to ${String(levels.at(-1))}`;
  return `levels ${levels.slice(0, -1).join(", ")} and ${String(levels.at(-1))}`;
}

const KIND_WORD: Readonly<Record<string, string>> = { Floor: "floor", Building: "tower", MAU: "fresh-air unit", Collection: "chilled-water riser" };

/** What a card's rooms share, in words; null when the graph found nothing they share. `kinds` names what each other id is. */
export function sharedWords(card: InboxCard, tower: Tower, kinds: ReadonlyMap<string, string> = new Map()): string | null {
  const shared = card.where.shared ?? [];
  if (shared.length === 0) return null;
  const floors = shared.filter((id) => tower.rooms.some((r) => r.floorId === id));
  const others = shared.filter((id) => !floors.includes(id));
  const parts: string[] = [];
  if (floors.length) parts.push(floorsWords(floors, tower));
  for (const id of others) parts.push(`${KIND_WORD[kinds.get(id) ?? ""] ?? "unit"} ${id}`);
  return parts.join(", ");
}

/** The card's place in a line: the store's own words for it, then rooms (and how many are still open) and a few names. */
export function whereLine(card: InboxCard): { place: string; rooms: string | null; names: string | null } {
  const { rooms, rooms_open: open, room_names: names, place } = card.where;
  const count = rooms === undefined ? null : `${String(rooms)} ${rooms === 1 ? "room" : "rooms"}${open !== undefined && open !== rooms ? `, ${String(open)} open now` : ""}`;
  const more = rooms !== undefined && names && rooms > names.length ? `, and ${String(rooms - names.length)} more` : "";
  return { place: place ?? "", rooms: count, names: names?.length ? `${names.join(", ")}${more}` : null };
}

// --- The humidity limit a visitor tries ----------------------------------------------------------------------------

const LIMIT_KEY = "barid-humidity-limit";

/** The limit the visitor kept, if any: a number from 30 to 90, else null. Works without storage. */
export function keptLimit(): number | null {
  try {
    const value = Number(localStorage.getItem(LIMIT_KEY));
    return Number.isFinite(value) && value >= 30 && value <= 90 && localStorage.getItem(LIMIT_KEY) !== null ? value : null;
  } catch {
    return null;
  }
}

export function keepLimit(limit: number | null): void {
  try {
    if (limit === null) localStorage.removeItem(LIMIT_KEY);
    else localStorage.setItem(LIMIT_KEY, String(limit));
  } catch {
    // A private window may refuse storage; the limit still applies to this visit.
  }
}

// --- Reading it, on the copy and from the bundle ----------------------------------------------------------------------

export type Read<T> = { phase: "loading" } | { phase: "ready"; value: T } | { phase: "error"; error: Error };

export interface HotelNight {
  tower: Tower;
  stays: Map<string, Stay[]>;
  findings: Finding[];
  rules: GuestRules;
  readings: Readings;
  /** The query runs behind it, for the page's own checks. */
  runs: { tower: RunResult; stays: RunResult; findings: RunResult; rules: RunResult };
}

const asError = (error: unknown) => (error instanceof Error ? error : new Error(String(error)));

async function readNight(): Promise<HotelNight> {
  const copy = await openYourCopy(HOTEL_SITE);
  const [towerRun, rulesRun, findingsRun, readingsFile] = await Promise.all([
    copy.run("web_explore_campus", {}),
    copy.run("web_explore_rules", {}),
    copy.run("fdd_room_findings", { card: null, limit: 5000 }),
    bundleFile("rooms.json", HOTEL_SITE),
  ]);
  const tower = towerOf(towerRun);
  const building = (towerRun.rows.find((r) => r.part === "building")?.props as { id?: unknown } | undefined)?.id;
  if (typeof building !== "string") throw new Error("the hotel has no building");
  const staysRun = await copy.run("agent_expected_use", { space: building, since: tower.lastDay, until: tower.lastDay, limit: 5000 });
  return { tower, stays: staysOf(staysRun), findings: findingsOf(findingsRun), rules: rulesOf(rulesRun), readings: readingsOf(readingsFile), runs: { tower: towerRun, stays: staysRun, findings: findingsRun, rules: rulesRun } };
}

/**
 * The hotel's night, read once the copy is open and again after each decision (a decision does not move these reads,
 * but the copy's data may have been reset). The last read stays while the next one runs.
 */
export function useHotelNight(): Read<HotelNight> {
  const { phase, decisions, error } = useYourCopy(HOTEL_SITE);
  const [read, setRead] = useState<Read<HotelNight>>({ phase: "loading" });
  useEffect(() => {
    if (phase !== "open") return;
    let live = true;
    readNight().then(
      (value) => {
        if (live) setRead({ phase: "ready", value });
      },
      (failure: unknown) => {
        if (live) setRead({ phase: "error", error: asError(failure) });
      },
    );
    return () => {
      live = false;
    };
  }, [phase, decisions]);
  return phase === "failed" && error ? { phase: "error", error } : read;
}

/** The hotel's own last hour of data (the end of `rooms.json`), for the top bar; null until it is read or when it fails. */
export function useHotelLastHour(): Date | null {
  const [last, setLast] = useState<Date | null>(null);
  useEffect(() => {
    let live = true;
    bundleFile("rooms.json", HOTEL_SITE).then(
      (json) => {
        if (live) setLast(new Date(`${readingsSpan(readingsOf(json)).last}+03:00`));
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, []);
  return last;
}

/** The kind each id is, for ids a card says its rooms share that are not floors (`agent_entity_lookup`). */
export function useKinds(ids: readonly string[]): ReadonlyMap<string, string> {
  const { phase } = useYourCopy(HOTEL_SITE);
  const key = ids.join(" ");
  const [kinds, setKinds] = useState<ReadonlyMap<string, string>>(new Map());
  useEffect(() => {
    if (phase !== "open" || !key) return;
    let live = true;
    openYourCopy(HOTEL_SITE)
      .then((copy) => copy.run("agent_entity_lookup", { ids: key.split(" ") }))
      .then(
        ({ rows }) => {
          if (live) setKinds(new Map(rows.flatMap((r) => (typeof r.id === "string" && typeof r.label === "string" ? [[r.id, r.label] as [string, string]] : []))));
        },
        () => undefined,
      );
    return () => {
      live = false;
    };
  }, [phase, key]);
  return useMemo(() => kinds, [kinds]);
}
