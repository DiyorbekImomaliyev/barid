import { runs, type Lane, type LaneSet } from "@/components/lanes/build";
import { calendarRuns, dailyLanes, type Measure, type Range } from "@/components/lanes/chart-set";
import { ranges } from "@/components/lane-sets";
import type { Readings } from "@/data/fields/hotel";
import { HOUR } from "@/data/time";
import type { DailyEnergy, Series } from "@/data/types";

/**
 * The hotel's rows for Charts: what the bundle holds for a guest room (its temperature, humidity and occupancy, hour by
 * hour from `rooms.json`) and for the building (its cooling, from `hourly.json` and `series.json`). The rows are the
 * lane engine's, the same as the campus's; nothing here reads the campus.
 */
export const HOTEL_ORDER: readonly Measure[] = ["temp", "humidity", "occupancy", "cooling"];

export interface HotelData {
  /** `hourly.json`: the building's meter, hour by hour. */
  series: Pick<Series, "start" | "hours" | "streams">;
  /** `series.json`: the calendar's kind of day and each meter's cooling. */
  daily: DailyEnergy;
  /** `rooms.json`: each guest room's temperature, humidity and occupancy for the last days. */
  readings: Readings;
  /** The tower, as the store names it, and the id its daily meter reads. */
  building: { id: string; name: string; meter: string };
  /** Plant electricity per kWh of cooling, from the hotel's manifest. */
  perCooling: number;
}

/** A finding on a room, as the hours it covered: `to` is null while it runs. */
export interface RoomSpan {
  from: number;
  to: number | null;
}

const readingsStart = (r: Readings) => Date.parse(`${r.start}+03:00`);

/** The hours the guest-room readings cover. */
export function hotelWindow(r: Readings): { t0: number; t1: number } {
  const t0 = readingsStart(r);
  return { t0, t1: t0 + r.hours * HOUR };
}

const has = (m: ReadonlyMap<string, readonly (number | null)[]>, zone: string | null) => zone !== null && m.has(zone);

/** What can be drawn for a place and window: a room's own readings, and the tower's cooling. */
export function hotelMeasures(d: HotelData, zone: string | null, range: Range): Measure[] {
  if (range === "year") return d.daily.size ? ["cooling"] : [];
  const r = d.readings;
  const meter = d.series.streams[d.building.meter] !== undefined;
  return HOTEL_ORDER.filter((m) => {
    if (m === "temp") return has(r.temp, zone);
    if (m === "humidity") return has(r.rh, zone);
    if (m === "occupancy") return has(r.occ, zone);
    return meter;
  });
}

export interface HotelOpts {
  zone: string | null;
  range: Range;
  measures: readonly Measure[];
  reference: boolean;
  /** The relative humidity above which a room is wet, for the humidity row's line. */
  humidityLimit: number;
  /** The hours the selected finding covered in each room it is on. */
  spans: ReadonlyMap<string, readonly RoomSpan[]> | null;
  /** The finding's one-line reading, for the sentence; null with no finding. */
  point: string | null;
  vs: string | null;
  roomName: (zone: string) => string;
}

/** Another room to draw on the same rows. */
export function hotelCompare(d: HotelData, zones: readonly string[], zone: string | null): string[] {
  return zone ? zones.filter((z) => z !== zone && d.readings.temp.has(z)) : [];
}

export function hotelLanes(d: HotelData, o: HotelOpts): LaneSet | null {
  const { building } = d;
  if (o.range === "year") {
    return dailyLanes(d.daily, { place: building.name, target: building.id, vs: null, ran: null, perCooling: d.perCooling });
  }
  const { t0, t1 } = hotelWindow(d.readings);
  const times = Array.from({ length: d.readings.hours }, (_, i) => t0 + i * HOUR);
  const s0 = Date.parse(d.series.start);
  const meter = d.series.streams[building.meter] ?? [];
  const want = (m: Measure) => o.measures.includes(m);
  const place = o.zone ? `${building.name} · ${o.roomName(o.zone)}` : building.name;
  const vsZone = o.vs && o.zone && o.vs !== o.zone && d.readings.temp.has(o.vs) ? o.vs : null;

  const lanes: Lane[] = [];
  const room = (m: ReadonlyMap<string, readonly (number | null)[]>, zone: string | null) => (zone ? [...(m.get(zone) ?? [])] : []);
  const compare = (m: ReadonlyMap<string, readonly (number | null)[]>) => (vsZone && o.vs ? { compare: { values: room(m, vsZone), label: o.roomName(o.vs) } } : {});
  const finite = (xs: readonly (number | null)[]) => xs.filter((v): v is number => v !== null);

  if (want("temp") && o.zone) {
    const temp = room(d.readings.temp, o.zone);
    const seen = finite([...temp, ...room(d.readings.temp, vsZone)]);
    if (seen.length) {
      lanes.push({
        kind: "value",
        id: "temp",
        title: "Room temp",
        values: temp,
        format: (v) => (Math.round(v * 10) / 10).toFixed(1),
        suffix: "°C",
        domain: [Math.floor(Math.min(...seen) - 0.5), Math.ceil(Math.max(...seen) + 0.5)],
        ...compare(d.readings.temp),
      });
    }
  }
  if (want("humidity") && o.zone) {
    const rh = room(d.readings.rh, o.zone);
    const seen = finite([...rh, ...room(d.readings.rh, vsZone)]);
    if (seen.length) {
      lanes.push({
        kind: "value",
        id: "rh",
        title: "Humidity",
        values: rh,
        format: (v) => String(Math.round(v)),
        suffix: "%",
        ...(o.reference ? { reference: { value: o.humidityLimit, label: "limit", unit: "%" } } : {}),
        domain: [Math.floor(Math.min(...seen) - 2), Math.ceil(Math.max(o.reference ? o.humidityLimit : -99, ...seen) + 2)],
        ...compare(d.readings.rh),
      });
    }
  }
  if (want("occupancy") && o.zone) {
    const occ = d.readings.occ.get(o.zone) ?? [];
    lanes.push({
      kind: "state",
      id: "occ",
      title: "Guest in room",
      segments: runs(
        times,
        (_, i) => (occ[i] ?? 0) > 0,
        (v) => (v ? "In" : "Out"),
        (v) => v,
      ),
      onWord: "In",
      offWord: "Out",
      blockWord: "in",
    });
  }
  if (want("cooling")) {
    const at = (t: number) => meter[Math.round((t - s0) / HOUR)] ?? null;
    lanes.push({
      kind: "value",
      id: "chw",
      title: "Electricity",
      gutterUnit: "for cooling, an hour",
      ...(o.zone ? { scope: "Whole building" } : {}),
      values: times.map((t) => {
        const v = at(t);
        return v === null ? null : v * d.perCooling;
      }),
      format: (v) => v.toFixed(v < 10 ? 1 : 0),
      suffix: "kWh",
    });
  }
  if (!lanes.length) return null;

  const spans = o.zone ? (o.spans?.get(o.zone) ?? []) : [];
  const marked = times.map((t) => spans.some((s) => t + HOUR > s.from && (s.to === null || t < s.to)));
  return {
    place,
    takeaway: o.point ?? "Readings",
    summary: `${place}, hourly`,
    headline: `${place}: ${lanes.map((l) => l.title.toLowerCase()).join(", ")}, hour by hour.${o.point ? ` ${o.point}.` : ""}${vsZone && o.vs ? ` Compared with ${o.roomName(o.vs)}.` : ""} Simulated.`,
    t0,
    t1,
    times,
    calendar: calendarRuns((day) => d.daily.get(day)?.day_type, t0, t1, false),
    waste: ranges(times, marked, HOUR),
    // A hotel card may be about comfort (too humid) as well as waste: the hour is marked, not priced.
    flagWord: "flagged",
    extraLabel: null,
    story: [],
    cursor: t1 - HOUR,
    lanes,
  };
}
