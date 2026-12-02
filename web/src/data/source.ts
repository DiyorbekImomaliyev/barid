import type { Campus, DailyEnergy, Fault, Meta, Rule, Series } from "@/data/types";

/**
 * Everything the screens read from the store's bundle, one field at a time. Each field has an entry in
 * `fields/registry.ts` that names where it comes from (a catalogue query or a bundle file); views see only this type
 * through `useData()`.
 */
export interface Dataset {
  /** The as-of instant of the store ("now" on Explore), and what built its bundle. */
  meta: Meta;
  /** Buildings, floors, zones, rooms, equipment, meters, schedules and the links between them. */
  campus: Campus;
  /** Every fault the detectors found, open or ended, with its rule and the zones it touches. */
  faults: Fault[];
  /** The detection rules, with their thresholds in words. */
  rules: Rule[];
  /** The hourly readings of the store's last weeks: room temperatures and targets, fans, supply air, building meters. */
  series: Series;
  /** The store's last year, day by day: the calendar's kind of day and the cooling each meter drew. */
  daily: DailyEnergy;
}

export type DatasetField = keyof Dataset;

/** Explore reads every field: its clock, the campus, faults and rules, and the readings beside the graph. */
export const EXPLORE_FIELDS = ["meta", "campus", "faults", "rules", "series", "daily"] as const satisfies readonly DatasetField[];

export type ExploreData = Pick<Dataset, (typeof EXPLORE_FIELDS)[number]>;

/** Where the screens get their data. One load serves every screen; a source decides how each field is read. */
export interface DataSource {
  load(): Promise<Dataset>;
}

/** Why a load failed, in the terms a screen can act on. */
export type DataErrorKind = "offline" | "unreachable" | "invalid";

export class DataError extends Error {
  readonly kind: DataErrorKind;

  constructor(kind: DataErrorKind, message: string, options?: ErrorOptions) {
    super(message, options);
    this.name = "DataError";
    this.kind = kind;
  }
}

/** How long a load may take before the screens say the data is not reachable. */
export const LOAD_TIMEOUT_MS = 5_000;

export function unreachableText(timeoutMs: number = LOAD_TIMEOUT_MS): string {
  return `Barid could not reach the building data within ${String(Math.round(timeoutMs / 1000))} s.`;
}
