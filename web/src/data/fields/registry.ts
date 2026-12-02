import type { DatasetField } from "@/data/source";

/**
 * Where each Dataset field comes from. "relate" is the catalogue query, by id, that the Relate source
 * (`source-wasm.ts`) runs in the browser; "bundle" is a file `make web-data` writes beside the graph from the store,
 * its Parquet streams and the committed reports (`fields/bundle.ts`). Moving a field is one edit here plus its entry in
 * that source's `READ`: no view changes.
 *
 * One more origin serves the reads a screen makes outside the Dataset (`SCREEN_READS`): "copy" is a catalogue query
 * run on the visitor's own copy of the graph (`data/commands.ts`). No field has any other origin.
 */
export type FieldEntry = { label: string } & (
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
