import { PEG } from "@/data/prefs";

const nf0 = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
const nf1 = new Intl.NumberFormat("en-GB", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const nf2 = new Intl.NumberFormat("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export const int = (n: number): string => nf0.format(Math.round(n));
export const one = (n: number): string => nf1.format(n);
export const two = (n: number): string => nf2.format(n);

/** Signed integer with a true minus sign. */
export const signed = (n: number): string => (n < 0 ? `−${int(-n)}` : int(n));

export const kwhTh = (n: number): string => `${int(n)}\u00a0kWh\u2009th`;
export const qar = (n: number): string => (n < 10 ? `QAR ${one(n)}` : `QAR ${int(n)}`);
export const tco2 = (n: number): string => `${n < 1 ? two(n) : one(n)} t CO₂`;

const TZ = "Asia/Qatar";

/**
 * A date formatter in British English whose short months all have three letters: the locale's own data spells
 * September "Sept" beside "Aug" and "Oct". Every short month on screen comes through here.
 */
export function dateFormat(options: Intl.DateTimeFormatOptions): { format: (date: Date | number) => string } {
  const fmt = new Intl.DateTimeFormat("en-GB", options);
  return { format: (date) => fmt.format(date).replace(/\bSept\b/, "Sep") };
}

const dateFmt = dateFormat({ timeZone: TZ, day: "numeric", month: "short" });
const dateYearFmt = dateFormat({ timeZone: TZ, day: "numeric", month: "short", year: "numeric" });
const longFmt = dateFormat({ timeZone: TZ, weekday: "short", day: "numeric", month: "short", year: "numeric" });
const timeFmt = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const weekdayFmt = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, weekday: "short" });

export const day = (d: Date): string => dateFmt.format(d);
export const dayYear = (d: Date): string => dateYearFmt.format(d);
export const longDay = (d: Date): string => longFmt.format(d);
export const time = (d: Date): string => timeFmt.format(d);
export const weekday = (d: Date): string => weekdayFmt.format(d);
export const dayTime = (d: Date): string => `${longFmt.format(d)}, ${timeFmt.format(d)}`;

/** A local calendar date string (YYYY-MM-DD) as a Date at local noon, safe for formatting. */
export const isoDay = (s: string): Date => new Date(`${s}T12:00:00+03:00`);

/** "2 h ago" under a day, then an absolute date. */
export function ago(then: Date, now: Date): string {
  const h = (now.getTime() - then.getTime()) / 3_600_000;
  if (h < 1) return `${String(Math.max(1, Math.round(h * 60)))} min ago`;
  if (h < 24) return `${String(Math.round(h))} h ago`;
  const d = Math.round(h / 24);
  if (d < 7) return `${String(d)} ${d === 1 ? "day" : "days"} ago`;
  return day(then);
}

/** "LH-L1-Z1" -> "L1 · Zone 1"; ids stay visible elsewhere in mono. */
export function zoneLabel(id: string): string {
  const m = /-(L\d)-Z(\d+)$/.exec(id);
  return m ? `${m[1] ?? ""} · Zone ${m[2] ?? ""}` : id;
}

export function levelLabel(level: number): string {
  return `L${String(level)}`;
}

/** Catalogue ids without their family prefix: agent_faults -> faults. */
export function shortQuery(id: string): string {
  return id.replace(/^(agent|fdd|mv)_/, "");
}

/** Plain chip labels for checked queries; the catalogue id stays in the popover. */
const QUERY_LABEL: Record<string, string> = {
  agent_energy_by_day_type: "Energy by day type",
  agent_fault_detail: "Fault details",
  fdd_blast_radius: "What else this affects",
  agent_faults: "Open faults",
  agent_calendar: "Calendar events",
  agent_equipment: "Equipment in place",
  agent_zone_occupancy: "Room use vs timetable",
  mv_outcomes: "Verified savings",
  agent_hourly_profile: "Hourly profile",
  agent_ets_capacity: "Cooling station capacity",
  fdd_fault_search: "Fault search",
  agent_daily_energy: "Daily energy",
};

export function queryLabel(id: string): string {
  return QUERY_LABEL[id] ?? shortQuery(id).replace(/_/g, " ");
}

const whole = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
const cents = new Intl.NumberFormat("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** QAR to US dollars at the fixed peg (3.64), cents only below $10 ("$1.65"), whole dollars above ("$1,342"). */
export const dollars = (qarAmount: number): string => {
  const v = Math.abs(qarAmount / PEG);
  return `${qarAmount < 0 ? "\u2212" : ""}${v < 10 ? cents.format(v) : whole.format(v)}`;
};

// The query console's row counts and timings.

export function formatNumber(value: number | null | undefined, digits = 0): string {
  if (value == null || !Number.isFinite(value)) return "\u2013";
  return value.toLocaleString("en", { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

export function formatMs(ms: number): string {
  if (ms < 1) return `${ms.toFixed(2)} ms`;
  if (ms < 100) return `${ms.toFixed(1)} ms`;
  if (ms < 10_000) return `${Math.round(ms).toLocaleString("en")} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

export function pluralise(count: number, one: string, many = `${one}s`): string {
  return `${formatNumber(count)} ${count === 1 ? one : many}`;
}
