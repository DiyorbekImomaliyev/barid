import { isOpenAt } from "@/data/model";
import { HOUR, readingIndex } from "@/data/time";
import type { Campus, Fault, Series } from "@/data/types";

/**
 * One reading per room group at the app time: the hour that ends at `t`.
 * The Inspector, the lane gutters and the 3D value pills all read through here, so one screen
 * never shows two "now" temperatures or two targets for the same room group.
 */
export interface ZoneReading {
  /** Mean air temperature over the hour, °C, one decimal. */
  temp: number | null;
  /** The setpoint the controls held in that hour, °C. */
  target: number | null;
  /** What that setpoint is: the occupied setpoint, a standby setpoint, or the unit's off setback. */
  targetWord: "in use" | "standby" | "unit off" | null;
  /** The zone's occupied setpoint from the store, °C. */
  occupied: number;
  /** The hour read, as instants. */
  from: number;
  to: number;
}

export function zoneReading(data: { campus: Pick<Campus, "zones">; series: Series }, zoneId: string, t: number): ZoneReading {
  const i = readingIndex(data, t);
  const zone = data.campus.zones.find((z) => z.id === zoneId);
  const occupied = zone?.setpoint_c ?? 23.5;
  const off = zone?.unoccupied_setpoint_c ?? 28;
  const temp = data.series.streams[`${zoneId}.ZN_T`]?.[i] ?? null;
  const target = data.series.streams[`${zoneId}.ZN_SP`]?.[i] ?? null;
  const targetWord = target === null ? null : target <= occupied ? "in use" : target >= off ? "unit off" : "standby";
  return { temp: temp === null ? null : Math.round(temp * 10) / 10, target, targetWord, occupied, from: t - HOUR, to: t };
}

/** "21.9" for a fact tag; the unit goes outside the tag. */
export const tempText = (v: number | null) => (v === null ? "–" : v.toFixed(1));
/** "23.5" or "26" as the store writes setpoints. */
export const spText = (v: number | null) => (v === null ? "–" : Number.isInteger(v) ? String(v) : v.toFixed(1));

/** Room groups with an open below-target alarm at `t` (the cold colour follows alarms, at the app time). */
export function coldZonesAt(data: { faults: readonly Fault[] }, t: number): Set<string> {
  return new Set(data.faults.filter((f) => f.rule_id === "zone_too_cold" && isOpenAt(f, new Date(t))).map((f) => f.equipment));
}

const hhmm = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Qatar", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
/** The hour a reading covers, "07:00–08:00". */
export const hourWords = (t: number) => `${hhmm.format(new Date(t - HOUR))}–${hhmm.format(new Date(t))}`;
