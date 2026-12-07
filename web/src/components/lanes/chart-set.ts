import { runs, type Lane, type LaneSet, type Segment } from "@/components/lanes/build";
import { bookedFn, DAY_WORD, evidenceOf, ranges } from "@/components/lane-sets";
import type { Episode } from "@/data/episodes";
import type { Names } from "@/data/names";
import type { ExploreData } from "@/data/source";
import type { Series } from "@/data/types";
import { DAY, HOUR, localDay } from "@/data/time";
import { dateFormat } from "@/lib/format";

/**
 * Charts is the full-screen state of Explore's lanes: the same engine (`EvidenceLanes`), the same app time, the same
 * selection (finding, building, room group), and the same rows (`lane-sets.ts`) for the hours behind a finding. This
 * file chooses which rows to draw over which window, for the campus store's readings. The hotel's own rows are in
 * `hotel-set.ts`; both read only what the bundle holds, and a row whose readings are not there is not offered.
 */
export type Range = "week" | "month" | "year";
export type Measure = "cooling" | "units" | "classes" | "temp" | "humidity" | "occupancy";

export const MEASURE_WORD: Record<Measure, string> = {
  cooling: "Cooling",
  units: "Air units",
  classes: "Classes",
  temp: "Room temp",
  humidity: "Humidity",
  occupancy: "Occupancy",
};
export const CAMPUS_ORDER: readonly Measure[] = ["cooling", "units", "classes", "temp"];

export const daily = (r: Range) => r === "year";

/**
 * The readings a chart draws, and the plant electricity per kWh of chilled-water cooling (`perCooling`, read from the
 * site's manifest by `data/fields/cooling.ts`): every energy figure a person reads is electricity; the meters count
 * cooling.
 */
export type Data = Pick<ExploreData, "campus" | "series" | "daily"> & { perCooling: number };

const fmtMonth = dateFormat({ month: "short", timeZone: "Asia/Qatar" });
const fmtDayNumber = dateFormat({ day: "numeric", timeZone: "Asia/Qatar" });
const fmtDay = dateFormat({ day: "numeric", month: "short", timeZone: "Asia/Qatar" });

/** "25–31 Oct", or "28 Sep – 4 Oct" across a month's end: the first and the last day of a window. */
export function spanWords(from: number, last: number): string {
  const sameMonth = fmtMonth.format(from) === fmtMonth.format(last);
  return sameMonth ? `${fmtDayNumber.format(from)}–${fmtDay.format(last)}` : `${fmtDay.format(from)} – ${fmtDay.format(last)}`;
}

const at0 = (day: string) => new Date(`${day}T00:00:00+03:00`).getTime();

/** The hours an hourly range draws: the last seven days of the readings, or all of them; whole days to the last hour. */
export function hourlyWindow(series: Pick<Series, "start" | "hours">, range: Range): { t0: number; t1: number } {
  const s0 = Date.parse(series.start);
  const t1 = s0 + series.hours * HOUR;
  return { t0: range === "month" ? s0 : Math.max(s0, t1 - 7 * DAY), t1 };
}

/** The first and the last day the daily readings cover, as instants of their midnights; null for none. */
export function dailySpan(days: ReadonlyMap<string, unknown>): { first: number; last: number } | null {
  const keys = [...days.keys()].sort();
  const first = keys[0];
  const last = keys[keys.length - 1];
  return first && last ? { first: at0(first), last: at0(last) } : null;
}

const wordOf = (kind: string) => DAY_WORD[kind] ?? kind.charAt(0).toUpperCase() + kind.slice(1);
/** The days that need no mark: the campus's term days and the hotel's weekdays. */
const ORDINARY: ReadonlySet<string> = new Set(["Term", "Weekday"]);

/** The kind of each day as a run of calendar segments over `t0` to `t1`, one word a run; days without classes stand out. */
export function calendarRuns(types: (day: string) => string | undefined, t0: number, t1: number, smooth: boolean): Segment[] {
  const times: number[] = [];
  for (let t = t0; t < t1; t += DAY) times.push(t);
  const raw = times.map((t) => types(localDay(t)) ?? "");
  const closed = (w: string) => w === "closed" || w === "saturday" || w === "weekend";
  // A long view names the period, not each weekend: closed days take the period around them unless they run past three days.
  const words = raw.map((w, i) => {
    if (!smooth || !closed(w)) return wordOf(w);
    let a = i;
    while (a > 0 && closed(raw[a - 1] ?? "")) a--;
    let b = i;
    while (b < raw.length - 1 && closed(raw[b + 1] ?? "")) b++;
    if (b - a + 1 > 3) return "Closed";
    const around = raw.slice(0, a).findLast((x) => !closed(x)) ?? raw.slice(b + 1).find((x) => !closed(x)) ?? "closed";
    return wordOf(around);
  });
  const out: Segment[] = [];
  times.forEach((t, i) => {
    const label = words[i] ?? "";
    const last = out[out.length - 1];
    if (last?.label === label) last.to = t + DAY;
    else out.push({ from: t, to: t + DAY, label, on: !ORDINARY.has(label) });
  });
  return out;
}

/** One tick a month, the year on January, over the days a long view covers. */
export function monthTicks(t0: number, t1: number): { t: number; label: string }[] {
  const out: { t: number; label: string }[] = [];
  const start = new Date(t0 + 3 * HOUR);
  for (let y = start.getUTCFullYear(), m = start.getUTCMonth(); ; m++) {
    if (m > 11) {
      m = 0;
      y++;
    }
    const t = new Date(`${String(y)}-${String(m + 1).padStart(2, "0")}-01T00:00:00+03:00`).getTime();
    if (t >= t1) break;
    if (t >= t0) out.push({ t, label: m === 0 ? String(y) : fmtMonth.format(new Date(t + 12 * HOUR)) });
  }
  return out;
}

/** The year or years of a long view, as the axis names it ("2025–26"). */
function yearWords(t0: number, t1: number): string {
  const a = new Date(t0 + 3 * HOUR).getUTCFullYear();
  const b = new Date(t1 - DAY + 3 * HOUR).getUTCFullYear();
  return a === b ? String(a) : `${String(a)}–${String(b).slice(2)}`;
}

/** The cooling of one meter each day over `[t0, t1)`: the plant's electricity, one reading a day, null for a day with none. */
export const dailyValues = (days: Data["daily"], target: string, times: readonly number[], perCooling: number): (number | null)[] =>
  times.map((t) => {
    const kwh = days.get(localDay(t))?.kwh[target];
    return kwh === undefined ? null : kwh * perCooling;
  });

export interface DailySpec {
  /** Plant electricity per kWh of cooling. */
  perCooling: number;
  /** The place the row is about, as the header names it. */
  place: string;
  /** What the daily meter reads for the place (a building's id). */
  target: string;
  /** The place compared on the same row, by what its meter reads and how it is named. */
  vs: { target: string; label: string } | null;
  /** The days a finding ran in this place, as instants `[from, to)`; `to` null while it runs. */
  ran: { from: number; to: number | null } | null;
}

/** The long view: one reading a day of a building's cooling over every day the bundle keeps. */
export function dailyLanes(days: Data["daily"], spec: DailySpec): LaneSet | null {
  const span = dailySpan(days);
  if (!span) return null;
  const t0 = span.first;
  const t1 = span.last + DAY;
  const times: number[] = [];
  for (let t = t0; t < t1; t += DAY) times.push(t);
  const values = dailyValues(days, spec.target, times, spec.perCooling);
  const total = values.reduce<number>((s, v) => s + (v ?? 0), 0);
  const ran = spec.ran;
  const marked = ran ? times.map((t) => t + DAY > ran.from && (ran.to === null || t < ran.to)) : [];
  const waste = ranges(times, marked, DAY);
  return {
    place: spec.place,
    takeaway: "Cooling by day",
    summary: `${spec.place}: cooling each day, ${spanWords(t0, span.last)}`,
    headline: `${spec.place}: cooling each day over ${String(times.length)} days, ${Math.round(total).toLocaleString("en-GB")} kWh of electricity in all.${spec.vs ? ` Compared with ${spec.vs.label}.` : ""} Simulated.`,
    t0,
    t1,
    times,
    calendar: calendarRuns((d) => days.get(d)?.day_type, t0, t1, true),
    waste,
    extraLabel: null,
    story: [],
    cursor: t1 - DAY,
    step: DAY,
    ticks: monthTicks(t0, t1),
    axisLabel: yearWords(t0, t1),
    lanes: [
      {
        kind: "value",
        id: "chw",
        title: "Electricity",
        gutterUnit: "for cooling, a day",
        values,
        format: (v) => v.toFixed(0),
        suffix: "kWh",
        ...(spec.vs ? { compare: { values: dailyValues(days, spec.vs.target, times, spec.perCooling), label: spec.vs.label } } : {}),
      },
    ],
  };
}

// --- The campus's hours ---------------------------------------------------------------------------------------------

const codeOf = (data: Data, building: string) => data.campus.buildings.find((b) => b.id === building)?.code ?? "";
const meterOf = (data: Data, building: string) => `${codeOf(data, building)}-M-CHW`;
const buildingOfZone = (data: Data, zone: string) => data.campus.floors.find((f) => f.id === data.campus.zones.find((z) => z.id === zone)?.floor)?.building;

/** Hourly readings exist for this building (the bundle keeps its weeks for the buildings' meters). */
export const hasHourly = (data: Data, building: string) => Boolean(data.series.streams[meterOf(data, building)]);

/** Room groups of a building that have hourly temperatures, for the room-group picker. */
export const zonesWithReadings = (data: Data, building: string) =>
  data.campus.zones.filter((z) => buildingOfZone(data, z.id) === building && data.series.streams[`${z.id}.ZN_T`]);

/** What can be drawn for a place and window. A day-wide view has the meter only. */
export function measuresFor(data: Data, building: string, zone: string | null, range: Range): Measure[] {
  if (daily(range)) return data.daily.size ? ["cooling"] : [];
  if (!hasHourly(data, building)) return [];
  return CAMPUS_ORDER.filter((m) => (m === "temp" ? zone !== null && Boolean(data.series.streams[`${zone}.ZN_T`]) : true));
}

function unitsOf(data: Data, building: string, zone: string | null): string[] {
  const zs = zone ? data.campus.zones.filter((z) => z.id === zone) : data.campus.zones.filter((z) => buildingOfZone(data, z.id) === building);
  return [...new Set(zs.map((z) => z.ahu ?? z.terminal).filter((u): u is string => Boolean(u && data.series.streams[`${u}.FAN_STATUS`])))].sort();
}

/** Like with like: other room groups for a room group (hourly); other buildings for a building (with hourly readings, unless by day). */
export function compareChoices(data: Data, names: Names, building: string, zone: string | null, range: Range): { value: string; label: string }[] {
  if (zone && !daily(range)) {
    return data.campus.buildings
      .flatMap((b) => zonesWithReadings(data, b.id).map((z) => ({ value: z.id, label: `${b.name} · ${names.zone(z.id)}` })))
      .filter((c) => c.value !== zone);
  }
  return data.campus.buildings.filter((b) => b.id !== building && (daily(range) || hasHourly(data, b.id))).map((b) => ({ value: b.id, label: b.name }));
}

export interface ChartOpts {
  building: string;
  zone: string | null;
  range: Range;
  measures: readonly Measure[];
  /** Reference lines: the room's target and the level of a closed day's hour. */
  reference: boolean;
  /** The open finding in the selection; its bands and sentence show where it covers the room group. */
  finding: Episode | null;
  /** A second place to draw on the same value rows: a building against a building, a room group against a room group. */
  vs: string | null;
}

const median = (xs: readonly number[]): number | null => {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? (s[m] ?? null) : ((s[m - 1] ?? 0) + (s[m] ?? 0)) / 2;
};

/** The cooling of a typical closed-day hour of a meter, from its own readings: what the building draws when nobody is in. */
function closedHourLevel(data: Data, meter: string): number | null {
  const stream = data.series.streams[meter] ?? [];
  const s0 = Date.parse(data.series.start);
  const idle: number[] = [];
  stream.forEach((v, i) => {
    const type = data.daily.get(localDay(s0 + i * HOUR))?.day_type;
    if (v !== null && (type === "closed" || type === "saturday")) idle.push(v);
  });
  const level = median(idle);
  return level === null ? null : level * data.perCooling;
}

const nonNull = (xs: readonly (number | null)[]): number[] => xs.filter((v): v is number => v !== null);

export function chartLanes(data: Data, names: Names, o: ChartOpts): LaneSet | null {
  const bName = names.building(o.building);
  const finding = o.finding;
  const covered = (zone: string | null) => finding !== null && zone !== null && finding.zones.includes(zone);

  if (daily(o.range)) {
    const vsBuilding = o.vs && o.vs !== o.building && data.campus.buildings.some((b) => b.id === o.vs) ? o.vs : null;
    const ran = finding?.building === o.building ? { from: finding.from, to: finding.to } : null;
    return dailyLanes(data.daily, {
      place: bName,
      target: o.building,
      vs: vsBuilding ? { target: vsBuilding, label: names.building(vsBuilding) } : null,
      ran,
      perCooling: data.perCooling,
    });
  }

  const { t0, t1 } = hourlyWindow(data.series, o.range);
  const s0 = Date.parse(data.series.start);
  const i0 = Math.round((t0 - s0) / HOUR);
  const times = Array.from({ length: Math.round((t1 - t0) / HOUR) }, (_, i) => t0 + i * HOUR);
  const slice = (id: string) => (data.series.streams[id] ?? []).slice(i0, i0 + times.length);
  const want = (m: Measure) => o.measures.includes(m);
  const zName = o.zone ? names.zone(o.zone) : null;
  const place = [bName, zName].filter(Boolean).join(" · ");
  const meter = meterOf(data, o.building);

  // The finding's own rule draws the bands, for a room group it covers: the same marks and sentence as its strip on Explore.
  const evidence = finding && covered(o.zone) ? evidenceOf(data, finding, times, i0) : null;
  const waste = evidence ? ranges(times, evidence.marked, HOUR) : [];

  // Compare, like with like: a room group against a room group (its temperature, and its building's meter if it is
  // another building), a building against a building (its meter). Both lines share the row's scale.
  const vsZone = o.vs && o.zone && o.vs !== o.zone && data.series.streams[`${o.vs}.ZN_T`] ? o.vs : null;
  const vsZoneBuilding = vsZone ? buildingOfZone(data, vsZone) : undefined;
  const vsMeterBuilding = vsZone
    ? vsZoneBuilding && vsZoneBuilding !== o.building
      ? vsZoneBuilding
      : null
    : o.vs && !o.zone && o.vs !== o.building && hasHourly(data, o.vs)
      ? o.vs
      : null;
  const vsCooling = vsMeterBuilding ? slice(meterOf(data, vsMeterBuilding)) : null;
  const vsTemp = vsZone ? slice(`${vsZone}.ZN_T`) : null;

  const lanes: Lane[] = [];
  if (want("cooling")) {
    const closed = o.reference ? closedHourLevel(data, meter) : null;
    lanes.push({
      kind: "value",
      id: "chw",
      title: "Electricity",
      gutterUnit: "for cooling, an hour",
      // The meter is the building's: with a room group open, the row says it covers every room.
      ...(o.zone ? { scope: "Whole building" } : {}),
      values: slice(meter).map((v) => (v === null ? null : v * data.perCooling)),
      format: (v) => v.toFixed(v < 10 ? 1 : 0),
      suffix: "kWh",
      ...(closed !== null ? { reference: { value: closed, label: "closed day", bare: true } } : {}),
      ...(vsCooling && vsMeterBuilding ? { compare: { values: vsCooling.map((v) => (v === null ? null : v * data.perCooling)), label: names.building(vsMeterBuilding) } } : {}),
    });
  }
  if (want("units")) {
    for (const u of unitsOf(data, o.building, o.zone)) {
      const fan = slice(`${u}.FAN_STATUS`);
      lanes.push({
        kind: "state",
        id: `fan-${u}`,
        title: data.campus.ahus.some((a) => a.id === u) ? names.ahu(u) : "Own fan coil",
        segments: runs(
          times,
          (_, i) => (fan[i] ?? 0) > 0.5,
          (v) => (v ? "Running" : "Off"),
          (v) => v,
        ),
        onWord: "Running",
        offWord: "Off",
        blockWord: "on",
      });
    }
  }
  if (want("classes")) {
    const zs = o.zone ? [o.zone] : data.campus.zones.filter((z) => buildingOfZone(data, z.id) === o.building).map((z) => z.id);
    const booked = bookedFn(data, zs);
    lanes.push({
      kind: "state",
      id: "booked",
      title: o.zone ? "Classes" : "Classes, any room",
      segments: runs(
        times,
        (t) => booked(t),
        (v) => (v ? "Class" : "None"),
        (v) => v,
      ),
      onWord: "Class",
      offWord: "None",
      blockWord: "class",
    });
  }
  if (want("temp") && o.zone) {
    const target = data.campus.zones.find((z) => z.id === o.zone)?.setpoint_c;
    const temp = slice(`${o.zone}.ZN_T`);
    const seen = nonNull([...temp, ...(vsTemp ?? [])]);
    const showTarget = o.reference && target !== undefined;
    if (seen.length) {
      lanes.push({
        kind: "value",
        id: "temp",
        title: "Room temp",
        values: temp,
        format: (v) => (Math.round(v * 10) / 10).toFixed(1),
        suffix: "°C",
        ...(showTarget ? { reference: { value: target, label: "target", unit: "°C" } } : {}),
        domain: [Math.floor(Math.min(...seen) - 0.5), Math.ceil(Math.max(showTarget ? target : -99, ...seen) + 0.5)],
        ...(vsTemp && vsZone ? { compare: { values: vsTemp, label: names.zone(vsZone) } } : {}),
      });
    }
  }
  if (!lanes.length) return null;

  const compared = vsZone ? names.zone(vsZone) : vsMeterBuilding ? names.building(vsMeterBuilding) : null;
  return {
    place,
    takeaway: evidence?.point ?? "Readings",
    summary: `${place}, hourly`,
    headline: `${place}: ${lanes.map((l) => l.title.toLowerCase()).join(", ")}, hour by hour.${evidence ? ` ${evidence.point}.` : ""}${compared ? ` Compared with ${compared}.` : ""} Simulated.`,
    t0,
    t1,
    times,
    calendar: calendarRuns((d) => data.daily.get(d)?.day_type, t0, t1, false),
    waste,
    extraLabel: null,
    story: [],
    cursor: t1 - HOUR,
    lanes,
  };
}
