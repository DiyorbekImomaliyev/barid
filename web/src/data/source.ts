import type { Hotel } from "@/data/hotel";
import type {
  Annotations,
  Campus,
  DailyEnergy,
  DayRow,
  Evidence,
  Fault,
  Intervention,
  Judgment,
  Meta,
  MvDaily,
  Rule,
  SampleMeta,
  Series,
} from "@/data/types";

/**
 * Everything the screens read, one field at a time. Each field has an entry in `fields/registry.ts` that names where
 * it comes from; a field can move from its fixture to a catalogue query without any view changing, because views see
 * only this type through `useData()`.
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
  /** The agent's judgments: claims, confidence, the query runs behind them and the fixes they recommend. */
  judgments: Judgment[];
  /** Fixes proposed or applied, each with its measured outcome once it has one. */
  interventions: Intervention[];
  /** The catalogue queries and the recorded runs (rows, timing) that back each claim. */
  evidence: Evidence;
  /** Daily baseline and actual for each measured fix, with its measurement report. */
  mv: MvDaily;
  /** What people wrote or decided that the stores do not hold yet: notes on findings and one dismissal. */
  annotations: Annotations;
  /** The sample fixtures' as-of instant (31 Dec 2025, 08:00), when they were made and the stores they came from. */
  sampleMeta: SampleMeta;
  /** The sample fixtures' hourly readings for December 2025. */
  sampleSeries: Series;
  /** The sample fixtures' daily cooling per meter with the day's type, 2024 to 2026. */
  sampleDaily: DayRow[];
  /** The hotel tower tonight: rooms, their state and the findings on them. */
  hotel: Hotel;
}

export type DatasetField = keyof Dataset;

/** Explore reads the store: its clock, the campus, faults and rules, and the readings beside the graph. */
export const EXPLORE_FIELDS = ["meta", "campus", "faults", "rules", "series", "daily"] as const satisfies readonly DatasetField[];

export type ExploreData = Pick<Dataset, (typeof EXPLORE_FIELDS)[number]>;

/**
 * The sample campus the screens not yet on the store read (Savings, Audit, Charts, Help, Settings): the store's
 * campus, faults and rules with the sample fixtures' judgments, fixes, evidence, clock, readings and notes.
 */
export interface CampusData {
  meta: SampleMeta;
  campus: Campus;
  faults: Fault[];
  rules: Rule[];
  judgments: Judgment[];
  interventions: Intervention[];
  evidence: Evidence;
  series: Series;
  daily: DayRow[];
  mv: MvDaily;
  annotations: Annotations;
}

export const CAMPUS_FIELDS = [
  "sampleMeta",
  "campus",
  "faults",
  "rules",
  "judgments",
  "interventions",
  "evidence",
  "sampleSeries",
  "sampleDaily",
  "mv",
  "annotations",
] as const satisfies readonly DatasetField[];

const samples = new WeakMap<object, CampusData>();

/** The sample campus out of the fields `CAMPUS_FIELDS` names; the same object for the same load. */
export function sampleCampus(data: Pick<Dataset, (typeof CAMPUS_FIELDS)[number]>): CampusData {
  const hit = samples.get(data);
  if (hit) return hit;
  const { sampleMeta, sampleSeries, sampleDaily, campus, faults, rules, judgments, interventions, evidence, mv, annotations } = data;
  const sample = { meta: sampleMeta, series: sampleSeries, daily: sampleDaily, campus, faults, rules, judgments, interventions, evidence, mv, annotations };
  samples.set(data, sample);
  return sample;
}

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
