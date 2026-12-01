import type { DatasetField } from "@/data/source";

/**
 * Where each Dataset field comes from. "fixture" is a file under `public/fixtures/` (or a generated sample) read by
 * the fixture source; "relate" is the catalogue query, by id, that the Relate source (`source-wasm.ts`) runs in the
 * browser; "bundle" is a file `make web-data` writes beside the graph from the store, its Parquet streams and the
 * committed reports (`fields/bundle.ts`). Moving a field is one edit here plus its entry in that source's `READ`: no
 * view changes. A screen that reads any fixture field shows the "Sample" pill.
 *
 * One more origin serves the reads a screen makes outside the Dataset (`SCREEN_READS`): "copy" is a catalogue query
 * run on the visitor's own copy of the graph (`data/commands.ts`). Only "fixture" is a sample.
 */
export type FieldEntry = { label: string } & (
  | { origin: "fixture" }
  | { origin: "relate"; query: string }
  | { origin: "copy"; query: string }
  | { origin: "bundle"; file: string }
);

export type FieldOrigin = FieldEntry["origin"];

export type FieldRegistry = Readonly<Record<DatasetField, FieldEntry>>;

export const FIELDS: FieldRegistry = {
  meta: { origin: "relate", query: "agent_store_horizon", label: "the as-of time" },
  campus: { origin: "relate", query: "web_explore_campus", label: "the buildings and their equipment" },
  faults: { origin: "relate", query: "web_explore_faults", label: "faults" },
  rules: { origin: "relate", query: "web_explore_rules", label: "detection rules" },
  series: { origin: "bundle", file: "hourly.json", label: "hourly readings" },
  daily: { origin: "bundle", file: "series.json", label: "daily energy and the calendar" },
  // The sample campus of the screens not yet on the store (Savings, Audit, Charts): fixtures until each moves.
  judgments: { origin: "fixture", label: "findings" },
  interventions: { origin: "fixture", label: "fixes and their outcomes" },
  evidence: { origin: "fixture", label: "query evidence" },
  mv: { origin: "fixture", label: "measured savings" },
  annotations: { origin: "fixture", label: "notes and a dismissal" },
  sampleMeta: { origin: "fixture", label: "the sample's as-of time" },
  sampleSeries: { origin: "fixture", label: "the sample's hourly readings" },
  sampleDaily: { origin: "fixture", label: "the sample's daily energy" },
  hotel: { origin: "fixture", label: "the hotel tower" },
};

/** What Today and Review read, none of it from the Dataset: the inbox and its context on the copy, and one file. */
export const SCREEN_READS = {
  inbox: { origin: "copy", query: "agent_inbox", label: "findings and the decisions on them" },
  places: { origin: "copy", query: "web_today_context", label: "where each finding is, and its work order" },
  path: { origin: "copy", query: "web_today_path", label: "the evidence path" },
  measured: { origin: "copy", query: "web_today_outcome", label: "what has been measured" },
  proofs: { origin: "bundle", file: "proofs.json", label: "how often the saving's range held on real meters" },
  horizon: { origin: "copy", query: "agent_store_horizon", label: "the last day of data" },
} as const satisfies Readonly<Record<string, FieldEntry>>;

export type ScreenRead = keyof typeof SCREEN_READS;

/** Every field, in registry order. */
export const DATASET_FIELDS = Object.keys(FIELDS) as DatasetField[];

/** Every field from its fixture, whatever `FIELDS` says: the whole sample, as the fixture source serves it. */
export const ALL_FIXTURES: FieldRegistry = Object.fromEntries(
  DATASET_FIELDS.map((field) => [field, { origin: "fixture", label: FIELDS[field].label }]),
) as unknown as FieldRegistry;

/** The fields among `fields` that a fixture serves, in registry order. */
export function fixtureFields(fields: Iterable<DatasetField>, registry: FieldRegistry = FIELDS): DatasetField[] {
  const wanted = new Set(fields);
  return DATASET_FIELDS.filter((f) => wanted.has(f) && registry[f].origin === "fixture");
}
