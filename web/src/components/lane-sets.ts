import type { LaneSet, Segment, StateLane, ValueLane } from "@/components/lanes/build";
import { runs } from "@/components/lanes/build";
import type { Episode } from "@/data/episodes";
import type { ExploreData } from "@/data/source";
import { DAY, HOUR, localDay } from "@/data/time";
import { dateFormat } from "@/lib/format";

/**
 * The hours behind a finding, as lanes: what the reading was, what it should have been, and whether a class was booked.
 * A room group shows its temperature against its setpoint; an air unit its cooling (or its supply air) against the
 * timetable; a cooling station its chilled-water supply and return. Each is built from the bundle's hourly readings for
 * the finding's last days; a finding that ended before those hours is read from the daily series.
 */

type Data = Pick<ExploreData, "campus" | "series" | "daily">;
export type Strip = { kind: "lanes"; set: LaneSet; note: string | null } | { kind: "none"; text: string };

/** Days shown around a finding's end: the last three, with half a day after it so the return to normal shows. */
const WINDOW_HOURS = 72;
const AFTER_HOURS = 12;
/** Days of the daily view: what is shown of a finding that ended before the hourly readings begin. */
const DAILY_DAYS = 42;

const at0 = (day: string) => new Date(`${day}T00:00:00+03:00`).getTime();
export const DAY_WORD: Readonly<Record<string, string>> = { term: "Term", closed: "Closed", saturday: "Saturday", break: "Break", ramadan: "Ramadan" };
/** Day kinds on which the campus is closed. */
const CLOSED_DAYS: ReadonlySet<string> = new Set(["closed", "saturday"]);
const one = (v: number) => v.toFixed(1);
const whole = (v: number) => String(Math.round(v));
const median = (xs: readonly number[]): number | null => {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? (s[m] ?? null) : ((s[m - 1] ?? 0) + (s[m] ?? 0)) / 2;
};
const finite = (xs: readonly (number | null)[]): number[] => xs.filter((v): v is number => v !== null);

/** Contiguous hours (or days) where `flags` hold, as ranges. */
export function ranges(times: readonly number[], flags: readonly boolean[], step: number): { from: number; to: number }[] {
  const out: { from: number; to: number }[] = [];
  times.forEach((t, i) => {
    if (!flags[i]) return;
    const last = out[out.length - 1];
    if (last?.to === t) last.to = t + step;
    else out.push({ from: t, to: t + step });
  });
  return out;
}

/** Is any room of these room groups booked in the hour that starts at `t`? Only on days with classes. */
export function bookedFn(data: Pick<ExploreData, "campus" | "daily">, zones: readonly string[]): (t: number) => boolean {
  const rooms = new Set(data.campus.rooms.filter((r) => zones.includes(r.zone)).map((r) => r.id));
  const meetings = data.campus.meetings.filter((m) => rooms.has(m.room));
  return (t) => {
    const type = data.daily.get(localDay(t))?.day_type;
    if (type !== "term" && type !== "ramadan") return false;
    const regime = type === "ramadan" ? "ramadan" : "regular";
    const dow = ((new Date(t + 3 * HOUR).getUTCDay() + 6) % 7) + 1;
    const minute = new Date(t + 3 * HOUR).getUTCHours() * 60;
    return meetings.some((m) => m.regime === regime && m.dow === dow && m.start < minute + 60 && m.end > minute);
  };
}

/** A scale that holds every value of the row with room above for its sentence. */
function domainOf(values: readonly number[], floor: number | null = null): [number, number] {
  const lo = floor ?? Math.floor(Math.min(...values)) - 1;
  const hi = Math.max(...values);
  return [lo, Math.ceil(hi + Math.max(1, (hi - lo) * 0.4))];
}

interface RowSpec {
  id: string;
  title: string;
  values: (number | null)[];
  suffix: string;
  format?: (v: number) => string;
  point: string;
  target?: { values: (number | null)[]; label: string };
  second?: { values: (number | null)[]; label: string };
  gutterUnit?: string;
  zeroBased?: boolean;
}

function valueRow(s: RowSpec): ValueLane {
  const all = finite([...s.values, ...(s.target?.values ?? []), ...(s.second?.values ?? [])]);
  const other = s.target ? { ...s.target, dashed: true } : s.second;
  return {
    kind: "value",
    id: s.id,
    title: s.title,
    values: s.values,
    suffix: s.suffix,
    format: s.format ?? one,
    point: s.point,
    ...(all.length ? { domain: domainOf(all, s.zeroBased ? 0 : null) } : {}),
    ...(other ? { compare: other } : {}),
    ...(s.gutterUnit ? { gutterUnit: s.gutterUnit } : {}),
  };
}

function stateRow(id: string, title: string, times: readonly number[], on: readonly boolean[], onWord: string, offWord: string): StateLane {
  const segments = runs(
    [...times],
    (_t, i) => on[i] === true,
    (v) => (v ? onWord : offWord),
    (v) => v,
  );
  return { kind: "state", id, title, segments, onWord, offWord, blockWord: onWord };
}

/** The day kind of each local day in the window, one calendar segment each; days without classes stand out. */
function calendarOf(data: Pick<ExploreData, "daily">, t0: number, t1: number): Segment[] {
  const out: Segment[] = [];
  for (let day = at0(localDay(t0)); day < t1; day += DAY) {
    const type = data.daily.get(localDay(day))?.day_type;
    if (type) out.push({ from: day, to: day + DAY, label: DAY_WORD[type] ?? type, on: type !== "term" });
  }
  return out;
}

interface Window {
  from: number;
  to: number | null;
}

/** The hours a finding ran, inside the hour starting at `t`. */
const runningIn = (w: Window, t: number): boolean => t + HOUR > w.from && (w.to === null || t < w.to);

interface Built {
  lanes: (ValueLane | StateLane)[];
  marked: boolean[];
  booked: boolean[];
  point: string;
}

const unitMeter = (unit: string) => `${unit}-M-CHW`;

/** A room group: its temperature against its setpoint, and whether a class was booked. */
function zoneLanes(data: Data, e: Episode, times: number[], i0: number): Built {
  const zone = e.fault.equipment;
  const z = data.campus.zones.find((x) => x.id === zone);
  const off = z?.unoccupied_setpoint_c ?? 28;
  const read = (id: string) => times.map((_, i) => data.series.streams[`${zone}.${id}`]?.[i0 + i] ?? null);
  const temp = read("ZN_T");
  const sp = read("ZN_SP");
  const isBooked = bookedFn(data, [zone]);
  const booked = times.map((t) => isBooked(t));
  const marked = times.map((t, i) => runningIn(e, t) && !booked[i] && (sp[i] ?? off) < off);
  const during = finite(temp.filter((_, i) => marked[i]));
  const heldAt = median(during);
  const target = median(finite(sp.filter((_, i) => marked[i])));
  const point =
    heldAt === null
      ? "No readings in the hours it ran"
      : e.rule === "zone_too_cold"
        ? `${one(heldAt)} °C against a ${target === null ? "" : `${one(target)} °C `}setpoint`
        : `Cooled to ${one(heldAt)} °C with no class`;
  return {
    marked,
    booked,
    point,
    lanes: [
      valueRow({ id: "temp", title: "Temperature", values: temp, suffix: "°C", point, target: { values: sp, label: "Setpoint" } }),
      stateRow("class", "Class booked", times, booked, "class", "none"),
    ],
  };
}

/** An air unit: its cooling against the timetable, or (when it cannot cool its supply air) its supply air against the target. */
function unitLanes(data: Data, e: Episode, times: number[], i0: number): Built {
  const unit = e.fault.equipment;
  const zones = data.campus.zones.filter((z) => z.ahu === unit).map((z) => z.id);
  const read = (id: string) => times.map((_, i) => data.series.streams[id]?.[i0 + i] ?? null);
  const fan = read(`${unit}.FAN_STATUS`);
  const isBooked = bookedFn(data, zones);
  const booked = times.map((t) => isBooked(t));
  const running = fan.map((v) => (v ?? 0) > 0.5);
  if (e.rule === "ahu_sat_high_cooling_saturated") {
    const sat = read(`${unit}.SAT`);
    const goal = read(`${unit}.SAT_SP`);
    const gap = sat.map((v, i) => (v !== null && goal[i] !== null ? v - (goal[i] ?? 0) : null));
    const marked = times.map((t, i) => runningIn(e, t) && running[i] === true && (gap[i] ?? 0) > 1);
    const high = median(finite(gap.filter((_, i) => marked[i])));
    const point = high === null ? "Supply air on target in the hours shown" : `Supply air ${one(high)} °C above its target`;
    return {
      marked,
      booked,
      point,
      lanes: [
        valueRow({ id: "supply", title: "Supply air", values: sat, suffix: "°C", point, target: { values: goal, label: "Target" } }),
        stateRow("fan", "Fan", times, running, "running", "off"),
      ],
    };
  }
  const kwh = read(unitMeter(unit));
  // A closed-day finding is about the day, not the timetable: a unit that serves offices has no class to compare with.
  const byDay = e.rule === "ahu_cooling_on_weekend";
  const closed = times.map((t) => CLOSED_DAYS.has(data.daily.get(localDay(t))?.day_type ?? ""));
  const marked = times.map((t, i) => runningIn(e, t) && running[i] === true && (byDay ? closed[i] === true : !booked[i]));
  const spent = finite(kwh.filter((_, i) => marked[i])).reduce((a, b) => a + b, 0);
  const point = spent > 0 ? `Cooled ${whole(spent)} kWh ${byDay ? "on a closed day" : "with no class booked"}` : "No cooling in the hours it ran";
  return {
    marked,
    booked,
    point,
    lanes: [
      valueRow({ id: "cooling", title: "Cooling", values: kwh, suffix: "kWh", format: whole, point, gutterUnit: "an hour", zeroBased: true }),
      byDay
        ? stateRow(
            "open",
            "Campus",
            times,
            closed.map((c) => !c),
            "open",
            "closed",
          )
        : stateRow("class", "Class booked", times, booked, "class", "none"),
    ],
  };
}

/** A cooling station: the chilled water it sends out and takes back. */
function stationLanes(data: Data, e: Episode, times: number[], i0: number): Built {
  const station = e.fault.equipment;
  const read = (id: string) => times.map((_, i) => data.series.streams[`${station}.${id}`]?.[i0 + i] ?? null);
  const supply = read("CHWS_T");
  const back = read("CHWR_T");
  const marked = times.map((t) => runningIn(e, t));
  const gap = finite(back.map((v, i) => (v !== null && supply[i] !== null ? v - (supply[i] ?? 0) : null)).filter((_, i) => marked[i]));
  const delta = median(gap);
  const point = delta === null ? "No readings in the hours it ran" : `Returns only ${one(delta)} °C warmer than it supplies`;
  return {
    marked,
    booked: times.map(() => false),
    point,
    lanes: [valueRow({ id: "chw", title: "Return water", values: back, suffix: "°C", point, second: { values: supply, label: "Supply" } })],
  };
}

const builderOf = (e: Episode) => (e.fault.equipment_kind === "Zone" ? zoneLanes : e.fault.equipment_kind === "ETS" ? stationLanes : unitLanes);

/**
 * The hours a finding marks over the hours `times` (which start `i0` hours into the readings) and its one-line reading,
 * by the same rule as its strip on Explore: Charts draws the same bands and says the same sentence.
 */
export function evidenceOf(data: Data, e: Episode, times: number[], i0: number): { marked: boolean[]; point: string } {
  const { marked, point } = builderOf(e)(data, e, times, i0);
  return { marked, point };
}

function hourly(data: Data, e: Episode): Strip {
  const s0 = Date.parse(data.series.start);
  const s1 = s0 + data.series.hours * HOUR;
  const t1 = Math.min(s1, (e.to ?? s1) + AFTER_HOURS * HOUR);
  const t0 = Math.max(s0, t1 - WINDOW_HOURS * HOUR);
  const times = Array.from({ length: Math.round((t1 - t0) / HOUR) }, (_, i) => t0 + i * HOUR);
  const i0 = Math.round((t0 - s0) / HOUR);
  const built = builderOf(e)(data, e, times, i0);
  if (!built.lanes.some((l) => l.kind === "value" && l.values.some((v) => v !== null))) return { kind: "none", text: "No readings for this finding in the days kept." };
  const set: LaneSet = {
    place: e.title,
    takeaway: built.point,
    summary: built.point,
    headline: `${e.title}: ${built.point}`,
    t0,
    t1,
    times,
    calendar: calendarOf(data, t0, t1),
    waste: ranges(times, built.marked, HOUR),
    shade: ranges(times, built.booked, HOUR),
    extraLabel: null,
    lanes: built.lanes,
    story: built.lanes.map((l) => l.id),
    cursor: t1 - HOUR,
  };
  return { kind: "lanes", set, note: null };
}

/** A finding that ended before the hourly readings begin: the day's cooling of what it was on, from the daily series. */
function daily(data: Data, e: Episode): Strip {
  const days = [...data.daily.keys()].sort();
  const first = days[0];
  const last = days[days.length - 1];
  if (!first || !last) return { kind: "none", text: "No daily readings are kept for this period." };
  const end = Math.min(at0(last) + DAY, at0(localDay(e.to ?? at0(last))) + 3 * DAY);
  const t1 = Math.max(at0(first) + DAY, end);
  const t0 = Math.max(at0(first), at0(localDay(e.from)) - 2 * DAY, t1 - DAILY_DAYS * DAY);
  if (e.lastSeen < at0(first)) return { kind: "none", text: `Readings from before ${first} are not kept in this copy.` };
  const times = Array.from({ length: Math.round((t1 - t0) / DAY) }, (_, i) => t0 + i * DAY);
  const target = e.fault.equipment_kind === "AHU" ? e.fault.equipment : (data.campus.buildings.find((b) => b.id === e.building)?.id ?? e.building ?? "");
  const kwh = times.map((t) => data.daily.get(localDay(t))?.kwh[target] ?? null);
  const marked = times.map((t) => t + DAY > e.from && (e.to === null || t < e.to));
  const ran = finite(kwh.filter((_, i) => marked[i]));
  const mean = ran.length ? ran.reduce((a, b) => a + b, 0) / ran.length : null;
  const what = e.fault.equipment_kind === "AHU" ? "The unit" : "The building";
  const point = mean === null ? "No cooling readings for these days" : `${what} drew ${whole(mean)} kWh a day while it ran`;
  const ticks: { t: number; label: string }[] = [];
  const label = dateFormat({ timeZone: "Asia/Qatar", day: "numeric", month: "short" });
  for (let t = t0; t < t1; t += 7 * DAY) ticks.push({ t, label: label.format(new Date(t + 12 * HOUR)) });
  const set: LaneSet = {
    place: e.title,
    takeaway: point,
    summary: point,
    headline: `${e.title}: ${point}`,
    t0,
    t1,
    times,
    calendar: calendarOf(data, t0, t1),
    waste: ranges(times, marked, DAY),
    extraLabel: null,
    lanes: [valueRow({ id: "cooling", title: "Cooling", values: kwh, suffix: "kWh", format: whole, point, gutterUnit: "a day", zeroBased: true })],
    story: ["cooling"],
    cursor: t1 - DAY,
    step: DAY,
    ticks,
    axisLabel: String(new Date(t0 + 12 * HOUR).getUTCFullYear()),
  };
  return { kind: "lanes", set, note: `Hourly readings are kept for the last ${String(Math.round(data.series.hours / 24))} days only; this one is shown by the day.` };
}

/** The lanes for a finding: its hours when the bundle keeps them, else its days, else why there is nothing to show. */
export function stripFor(data: Data, e: Episode): Strip {
  const s0 = Date.parse(data.series.start);
  return e.to !== null && e.to <= s0 ? daily(data, e) : hourly(data, e);
}
