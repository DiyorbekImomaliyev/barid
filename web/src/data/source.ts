import type { Hotel } from "@/data/hotel";
import type { Annotations, Campus, DayRow, Evidence, Fault, Intervention, Judgment, Meta, MvDaily, Rule, Series } from "@/data/types";

/**
 * Everything the screens read, one field at a time. Each field has an entry in `fields/registry.ts` that names where
 * it comes from; a field can move from its fixture to a catalogue query without any view changing, because views see
 * only this type through `useData()`.
 */
export interface Dataset {
  /** The as-of instant every screen reads ("now"), when the export ran, and the stores it read. */
  meta: Meta;
  /** Buildings, floors, zones, rooms, equipment, meters, schedules and the links between them. */
  campus: Campus;
  /** Every fault the detectors found, open or ended, with its rule and the zones it touches. */
  faults: Fault[];
  /** The detection rules, with their thresholds in words. */
  rules: Rule[];
  /** The agent's judgments: claims, confidence, the query runs behind them and the fixes they recommend. */
  judgments: Judgment[];
  /** Fixes proposed or applied, each with its measured outcome once it has one. */
  interventions: Intervention[];
  /** The catalogue queries and the recorded runs (rows, timing) that back each claim. */
  evidence: Evidence;
  /** Hourly readings for December 2025: cooling energy, room temperatures and schedules. */
  series: Series;
  /** Daily cooling energy per meter with the day's type (class, break, weekend). */
  daily: DayRow[];
  /** Daily baseline and actual for each measured fix, with its measurement report. */
  mv: MvDaily;
  /** The hotel tower tonight: rooms, their state and the findings on them. */
  hotel: Hotel;
  /** What people wrote or decided that the stores do not hold yet: notes on findings and one dismissal. */
  annotations: Annotations;
}

export type DatasetField = keyof Dataset;

/** The campus screens read every field but the hotel. */
export type CampusData = Omit<Dataset, "hotel">;

export const CAMPUS_FIELDS = [
  "meta",
  "campus",
  "faults",
  "rules",
  "judgments",
  "interventions",
  "evidence",
  "series",
  "daily",
  "mv",
  "annotations",
] as const satisfies readonly Exclude<DatasetField, "hotel">[];

export const HOTEL_FIELDS = ["hotel"] as const satisfies readonly DatasetField[];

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
