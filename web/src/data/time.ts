import { useSyncExternalStore } from "react";
import type { CampusData } from "@/data/source";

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

/** The hours the time can stand on: the hourly series, from its first full hour to the snapshot. */
export function timeWindow(data: CampusData): { min: number; max: number } {
  return { min: new Date(data.series.start).getTime() + HOUR, max: new Date(data.meta.as_of).getTime() };
}

export const clampTime = (data: CampusData, t: number) => {
  const w = timeWindow(data);
  return Math.max(w.min, Math.min(w.max, Math.round(t / HOUR) * HOUR));
};

/** The time every view stands on, and whether it is the latest data. */
export function useNow(data: CampusData): { t: Date; latest: boolean } {
  const raw = useRaw();
  const { max } = timeWindow(data);
  const t = raw === null ? max : clampTime(data, raw);
  return { t: new Date(t), latest: t === max };
}

/** Index into the hourly series of the hour that ends at `t` (a "now" reading is the last full hour). */
export function readingIndex(data: CampusData, t: number): number {
  return Math.round((t - new Date(data.series.start).getTime()) / HOUR) - 1;
}

/** Local (Doha) calendar day of an instant, "2025-12-31". */
export const localDay = (t: number) => new Date(t + 3 * HOUR).toISOString().slice(0, 10);
