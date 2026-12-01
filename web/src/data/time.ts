import { useSyncExternalStore } from "react";
import type { Series } from "@/data/types";

/**
 * One time for the whole app. `null` means "latest" (the snapshot's as-of time).
 * The scrubber, the lane cursor and the step keys write it; the lanes, the 3D tints and values,
 * the Inspector's "Now", the top bar and Today's header read it.
 */
export const HOUR = 3_600_000;
export const DAY = 24 * HOUR;

let at: number | null = null;
const listeners = new Set<() => void>();
const emit = () => {
  for (const l of listeners) l();
};

export function setViewTime(t: number | null) {
  if (t === at) return;
  at = t;
  emit();
}

function useRaw(): number | null {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => at,
  );
}

/** What the time reads from a screen's data: its as-of instant. */
export interface Clock {
  meta: { as_of: string };
}

/** The days the time can stand in: the year to the as-of day. */
export const WINDOW_DAYS = 365;

/**
 * The hours the time can stand on: the last 365 days to the as-of instant, from the first day's first full hour.
 * Faults, the calendar and daily energy cover all of it; hourly readings cover only their own last weeks.
 */
export function timeWindow(data: Clock): { min: number; max: number } {
  const max = new Date(data.meta.as_of).getTime();
  const first = new Date(`${localDay(max)}T00:00:00+03:00`).getTime() - (WINDOW_DAYS - 1) * DAY;
  return { min: first + HOUR, max };
}

export const clampTime = (data: Clock, t: number) => {
  const w = timeWindow(data);
  return Math.max(w.min, Math.min(w.max, Math.round(t / HOUR) * HOUR));
};

/** The time every view stands on, and whether it is the latest data. */
export function useNow(data: Clock): { t: Date; latest: boolean } {
  const raw = useRaw();
  const { max } = timeWindow(data);
  const t = raw === null ? max : clampTime(data, raw);
  return { t: new Date(t), latest: t === max };
}

/** Index into the hourly series of the hour that ends at `t` (a "now" reading is the last full hour). */
export function readingIndex(data: { series: Pick<Series, "start"> }, t: number): number {
  return Math.round((t - new Date(data.series.start).getTime()) / HOUR) - 1;
}

/** Local (Doha) calendar day of an instant, "2025-12-31". */
export const localDay = (t: number) => new Date(t + 3 * HOUR).toISOString().slice(0, 10);
