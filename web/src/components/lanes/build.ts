import type { BreakExtra, Facts } from "@/data/facts";
import { impactOf, type Finding } from "@/data/model";
import type { Names } from "@/data/names";
import { spText } from "@/data/readings";
import { readingIndex } from "@/data/time";
import type { CampusData } from "@/data/source";
import { dateFormat } from "@/lib/format";

const HOUR = 3_600_000;

export interface Segment {
  from: number;
  to: number;
  label: string;
  on: boolean;
}

export interface ValueLane {
  kind: "value";
  id: string;
  title: string;
  values: (number | null)[];
  reference?: {
    value: number;
    label: string;
    /** Fact key and text for the reference value; the text matches the fact's text elsewhere. */
    factKey?: string;
    text?: string;
    /** Unit after the value in the label. */
    unit?: string;
    /** The line's meaning in words only, no number ("campus closed"). */
    bare?: boolean;
  };
  /** A word under the title in the gutter ("per hour"), so the value reads with its rate. */
  gutterUnit?: string;
  /** Fact key for the gutter value at the cursor. */
  factKey?: string;
  format: (v: number) => string;
  /** What the reading covers when it is wider than the place in the header ("Whole building" for a room group). */
  scope?: string;
  /** Unit after a value in the gutter ("8\u00a0kWh"). */
  suffix: string;
  domain?: [number, number];
  /** Values above the domain are clipped; the note says so. */
  clipNote?: string;
  /** Fill the area between the line and the reference inside waste bands. */
  extraArea?: boolean;
  /**
   * A second line on the same row, named in the gutter with its value: another place's in `series-3` (Charts), or with
   * `dashed` the row's own target, drawn like a reference line.
   */
  compare?: { values: (number | null)[]; label: string; dashed?: boolean };
  /** What the row shows, as a sentence ("Cooled to 21.5 °C with no class"), written on the row itself. */
  point?: string;
}

export interface StateLane {
  kind: "state";
  id: string;
  title: string;
  segments: Segment[];
  onWord: string;
  offWord: string;
  /** The word written on an "on" block itself ("on", "class"), so the row does not read as a Gantt chart. */
  blockWord: string;
}

export type Lane = ValueLane | StateLane;

export interface LaneSet {
  /** Where the lanes look, for the drawer header. */
  place: string;
  /** The chart's takeaway, 8 words or fewer. */
  takeaway: string;
  summary: string;
  t0: number;
  t1: number;
  times: number[];
  calendar: Segment[];
  waste: { from: number; to: number }[];
  /** The word beside a marked hour: "wasted" unless the finding is not about wasted energy (a room too humid). */
  flagWord?: string;
  /** Hours a class is booked, shaded behind the value lanes. */
  shade?: { from: number; to: number }[];
  /** One label for the extra area, from the same fact as the cards. */
  extraLabel: string | null;
  lanes: Lane[];
  /** The ids of the two lanes the takeaway names; the lanes open with these. */
  story: string[];
  headline: string;
  cursor: number;
  /** The width of one reading: an hour (default) or a day (Charts' year view). */
  step?: number;
  /** Axis labels when they are not one per day (Charts' year view: one per month). */
  ticks?: { t: number; label: string }[];
  /** The axis gutter's word when it is not the month ("2025"). */
  axisLabel?: string;
}

export interface Recipe {
  meter: string;
  zone: string;
  kind: "break" | "standby";
  extra: (f: Facts) => BreakExtra;
}

/** Which meter, zone and rule each finding's evidence uses. Units and zones come from the finding's own graph rows. */
const RECIPES: Record<string, Recipe> = {
  "J-3b8f8a29288e": { meter: "LH-M-CHW", zone: "LH-L1-Z1", kind: "break", extra: (f) => f.lh },
  "J-e8ced5148a09": { meter: "LH-M-CHW", zone: "LH-L1-Z3", kind: "standby", extra: (f) => f.lh },
  "J-32793b7bbe65": { meter: "ENG-M-CHW", zone: "ENG-L1-Z1", kind: "break", extra: (f) => f.eng },
};

export const recipeOf = (findingId: string | null | undefined): Recipe | null => (findingId ? (RECIPES[findingId] ?? null) : null);

export function hasLanes(findingId: string | null | undefined): boolean {
  return Boolean(findingId && RECIPES[findingId]);
}

export function defaultZone(findingId: string): string | null {
  return RECIPES[findingId]?.zone ?? null;
}

function dowOf(t: number): number {
  const d = new Date(t + 3 * HOUR).getUTCDay();
  return ((d + 6) % 7) + 1;
}

export const localDay = (t: number) => new Date(t + 3 * HOUR).toISOString().slice(0, 10);
const hh = (t: number) => `${String(new Date(t + 3 * HOUR).getUTCHours()).padStart(2, "0")}:00`;

export function runs<T>(times: number[], value: (t: number, i: number) => T, label: (v: T) => string, on: (v: T) => boolean): Segment[] {
  const out: Segment[] = [];
  let start = 0;
  for (let i = 1; i <= times.length; i++) {
    const a = times[start];
    if (a === undefined) break;
    const va = value(a, start);
    const t = times[i];
    if (t !== undefined && label(value(t, i)) === label(va)) continue;
    out.push({ from: a, to: t ?? a + (i - start) * HOUR, label: label(va), on: on(va) });
    start = i;
  }
  return out;
}

/** Day type per local day for a meter ("term", "break", "closed"), from the daily export. */
export function dayTypes(data: CampusData, meter: string): Map<string, string> {
  return new Map(data.daily.filter((d) => d.meter === meter).map((d) => [d.day, d.day_type]));
}

/** Is any room in these room groups booked in the hour that starts at `t`? Term days only. */
export function bookedFn(data: CampusData, zoneIds: string | string[], dayType: Map<string, string>) {
  const zs = typeof zoneIds === "string" ? [zoneIds] : zoneIds;
  const roomIds = new Set(data.campus.rooms.filter((r) => zs.includes(r.zone)).map((r) => r.id));
  const meetings = data.campus.meetings.filter((m) => roomIds.has(m.room) && m.regime === "regular");
  return (t: number) => {
    if (dayType.get(localDay(t)) !== "term") return false;
    const dow = dowOf(t);
    const minute = new Date(t + 3 * HOUR).getUTCHours() * 60;
    return meetings.some((m) => m.dow === dow && m.start < minute + 60 && m.end > minute);
  };
}

/** The standby setpoint a zone holds when it rests (between occupied and off), or its occupied setpoint if it never rests. */
export function standbyOf(data: CampusData, zoneId: string): number {
  const zone = data.campus.zones.find((z) => z.id === zoneId);
  const occupied = zone?.setpoint_c ?? 23.5;
  const sp = data.series.streams[`${zoneId}.ZN_SP`] ?? [];
  return Math.max(...sp.filter((v): v is number => v !== null && v < (zone?.unoccupied_setpoint_c ?? 28)), occupied);
}

const maskCache = new WeakMap<CampusData, Map<string, boolean[]>>();

/**
 * Hour by hour over the whole hourly series: does this zone waste by the finding's rule?
 * One rule for the lanes' bands and the 3D tints. `null` for a finding with no hourly recipe.
 */
export function zoneWasteMask(data: CampusData, findingId: string, zoneId: string): boolean[] | null {
  const recipe = RECIPES[findingId];
  if (!recipe) return null;
  let cache = maskCache.get(data);
  if (!cache) {
    cache = new Map();
    maskCache.set(data, cache);
  }
  const key = `${findingId}|${zoneId}`;
  const hit = cache.get(key);
  if (hit) return hit;
  const zone = data.campus.zones.find((z) => z.id === zoneId);
  const s = data.series;
  const start = new Date(s.start).getTime();
  const fan = s.streams[`${zone?.ahu ?? ""}.FAN_STATUS`] ?? [];
  const temp = s.streams[`${zoneId}.ZN_T`] ?? [];
  const dayType = dayTypes(data, recipe.meter);
  const booked = bookedFn(data, zoneId, dayType);
  const standbySp = standbyOf(data, zoneId);
  const mask: boolean[] = [];
  for (let i = 0; i < s.hours; i++) {
    const t = start + i * HOUR;
    const running = (fan[i] ?? 0) > 0.5 && !booked(t);
    mask.push(recipe.kind === "break" ? running && dayType.get(localDay(t)) === "break" : running && (temp[i] ?? 99) < standbySp - 2);
  }
  cache.set(key, mask);
  return mask;
}

/**
 * Is a room group wasting at `t` under any of these findings' rules?
 * A finding without a rule (no recipe) counts as wasting: Barid does not claim "not wasting" without a rule.
 */
export function wastingAt(data: CampusData, findings: readonly Finding[], zoneId: string, t: number): boolean {
  const i = readingIndex(data, t);
  return findings.some((f) => {
    if (!f.zones.includes(zoneId)) return false;
    const m = zoneWasteMask(data, f.id, zoneId);
    return m ? (m[i] ?? false) : true;
  });
}

/**
 * Evidence for one finding, from the exported hourly series: the last two term days for contrast,
 * then the break, to the top bar's time.
 */
export function findingLanes(data: CampusData, facts: Facts, names: Names, finding: Finding, zoneParam?: string | null): LaneSet | null {
  const recipe = RECIPES[finding.id];
  if (!recipe) return null;
  const zoneId = zoneParam && finding.zones.includes(zoneParam) ? zoneParam : recipe.zone;
  const zone = data.campus.zones.find((z) => z.id === zoneId);
  const ahu = zone?.ahu ?? "";
  const building = data.campus.buildings.find((b) => b.code === recipe.meter.split("-")[0]);
  const s = data.series;
  const start = new Date(s.start).getTime();
  const asOf = facts.asOf.getTime();
  const dayType = dayTypes(data, recipe.meter);
  // A break story starts on the first break day, so the scale fits the break and nothing is "off scale";
  // the class days before it are Charts' job. Other stories keep the last two term days for contrast.
  const firstBreak = [...dayType]
    .filter(([d, v]) => v === "break" && d >= "2025-12-16")
    .map(([d]) => d)
    .sort()[0];
  const t0 = new Date(`${recipe.kind === "break" && firstBreak ? firstBreak : "2025-12-16"}T00:00:00+03:00`).getTime();
  const t1 = asOf;
  const i0 = Math.round((t0 - start) / HOUR);
  const i1 = Math.round((t1 - start) / HOUR);
  const times: number[] = [];
  for (let i = i0; i < i1; i++) times.push(start + i * HOUR);
  const slice = (id: string) => (s.streams[id] ?? []).slice(i0, i1);
  // Energy reads as plant electricity everywhere; the meter's cooling converts at the stated plant efficiency.
  const toElec = impactOf(1, facts.assumptions).kwhElec;
  const holidays = new Set(data.campus.events.filter((e) => e.kind === "public_holiday").map((e) => e.first_day));
  const word = (t: number) => {
    const d = localDay(t);
    const dt = dayType.get(d) ?? "";
    if (dt === "term") return "Term";
    if (dt === "break") return "Break";
    return holidays.has(d) ? "Holiday" : "Weekend";
  };
  const calendar = runs(
    times,
    (t) => word(t),
    (v) => v,
    (v) => v === "Break",
  );

  const fan = slice(`${ahu}.FAN_STATUS`);
  const cooling = slice(recipe.meter).map((v) => (v === null ? null : v * toElec));
  const temp = slice(`${zoneId}.ZN_T`);
  const booked = bookedFn(data, zoneId, dayType);

  const ex = recipe.extra(facts);
  const closedLevel = ex.closedHour.value * toElec;
  const occupied = zone?.setpoint_c ?? 23.5;
  const standbySp = standbyOf(data, zoneId);
  const full = zoneWasteMask(data, finding.id, zoneId) ?? [];
  const wasteMask = times.map((_, i) => full[i0 + i] ?? false);
  const waste = runs(
    times,
    (_, i) => wasteMask[i] ?? false,
    (v) => (v ? "w" : ""),
    (v) => v,
  )
    .filter((r) => r.on)
    .map((r) => ({ from: r.from, to: r.to }));

  // Scale to the problem: from the first break day there is nothing to clip.
  const allMax = Math.max(...cooling.filter((v): v is number => v !== null), closedLevel);
  const top = Math.ceil(allMax * 1.15);

  const name = names.zone(zoneId);
  const temps = temp.filter((v): v is number => v !== null);
  const reference = recipe.kind === "break" ? occupied : standbySp;
  const tLo = Math.floor(Math.min(...temps) - 0.5);
  const tHi = Math.ceil(Math.max(reference, ...temps) + 0.5);
  const wasteTemps = temp.filter((v, i): v is number => v !== null && (wasteMask[i] ?? false));
  const wasteDays = new Set(waste.map((w) => localDay(w.from)));
  const fullDays = [...wasteDays].filter((d) => d < localDay(asOf)).length;
  const today = wasteDays.has(localDay(asOf));
  const w0 = waste[0];
  const hours = w0 ? `${hh(w0.from)} to ${hh(w0.to)}` : "";
  const unit = names.ahu(ahu);
  const daysText = `${String(fullDays)} break days (${ex.range.text})${today ? ` and since 07:00 on ${dateFormat({ day: "numeric", month: "short", timeZone: "Asia/Qatar" }).format(asOf)}` : ""}`;

  const summary =
    recipe.kind === "break"
      ? `${unit} ran ${hours} on ${daysText}, with no classes booked`
      : `${name} stayed at about ${String(Math.round(wasteTemps.reduce((a, v) => a + v, 0) / Math.max(1, wasteTemps.length)))}\u00a0°C while empty, against an empty-room target of ${String(standbySp)}\u00a0°C`;
  const headline =
    recipe.kind === "break"
      ? `${unit} ran ${hours} on ${daysText}, while ${name} had no classes.`
      : `Since ${finding.firstSeen ? dateFormat({ day: "numeric", month: "short", timeZone: "Asia/Qatar" }).format(finding.firstSeen) : "the break began"}, ${name} have been cooled while empty instead of held at ${String(standbySp)}\u00a0°C. ${unit} runs, and the rooms sit ${String(Math.round(standbySp - Math.min(...wasteTemps)))}\u00a0°C or more below it.`;

  return {
    place: `${building?.name ?? ""} · ${names.floor(zone?.floor ?? "")} · ${name}`,
    takeaway: recipe.kind === "break" ? "Cooling ran with no classes" : "Empty rooms were kept too cold",
    t0,
    t1,
    times,
    calendar,
    waste,
    extraLabel: recipe.kind === "break" ? `${building?.name ?? ""}, all rooms: ${ex.elec.text}\u00a0kWh extra over ${ex.days.text} break days` : null,
    story: recipe.kind === "break" ? ["chw", "booked"] : ["booked", "temp"],
    cursor: t1 - HOUR,
    summary,
    headline,
    lanes: [
      {
        kind: "value",
        id: "chw",
        title: "Electricity",
        values: cooling,
        reference: { value: closedLevel, label: "closed day", bare: true },
        gutterUnit: "for cooling, an hour",
        format: (v) => v.toFixed(v < 10 ? 1 : 0),
        suffix: "kWh",
        domain: [0, top],
        extraArea: recipe.kind === "break",
      },
      {
        kind: "state",
        id: "fan",
        title: unit,
        segments: runs(
          times,
          (_, i) => (fan[i] ?? 0) > 0.5,
          (v) => (v ? "Running" : "Off"),
          (v) => v,
        ),
        onWord: "Running",
        offWord: "Off",
        blockWord: "on",
      },
      {
        kind: "state",
        id: "booked",
        title: "Classes",
        segments: runs(
          times,
          (t) => booked(t),
          (v) => (v ? "Class" : "None"),
          (v) => v,
        ),
        onWord: "Class",
        offWord: "None",
        blockWord: "class",
      },
      {
        kind: "value",
        id: "temp",
        title: "Room temp",
        values: temp,
        factKey: `zone.${zoneId}.temp`,
        reference: {
          value: reference,
          label: recipe.kind === "break" ? "target" : "empty",
          factKey: `zone.${zoneId}.${recipe.kind === "break" ? "occupied" : "standby"}`,
          text: spText(reference),
          unit: "°C",
        },
        format: (v) => (Math.round(v * 10) / 10).toFixed(1),
        suffix: "°C",
        domain: [tLo, tHi],
      },
    ],
  };
}

export function indexAt(set: LaneSet, t: number): number {
  return Math.max(0, Math.min(set.times.length - 1, Math.round((t - set.t0) / (set.step ?? HOUR))));
}
