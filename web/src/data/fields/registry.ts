import type { DatasetField } from "@/data/source";

/**
 * Where each Dataset field comes from. "fixture" is a file under `public/fixtures/` (or a generated sample) read by
 * the fixture source; "relate" is the catalogue query, by id, that the Relate source (`source-wasm.ts`) runs in the
 * browser. Moving a field is one edit here plus its entry in that source's `READ`: no view changes. A screen that
 * reads any fixture field shows the "Sample" pill.
 */
export type FieldEntry = { label: string } & ({ origin: "fixture" } | { origin: "relate"; query: string });

export type FieldOrigin = FieldEntry["origin"];

export type FieldRegistry = Readonly<Record<DatasetField, FieldEntry>>;

export const FIELDS: FieldRegistry = {
  meta: { origin: "fixture", label: "the as-of time" },
  campus: { origin: "relate", query: "web_explore_campus", label: "the buildings and their equipment" },
  faults: { origin: "relate", query: "web_explore_faults", label: "faults" },
  rules: { origin: "relate", query: "web_explore_rules", label: "detection rules" },
  judgments: { origin: "fixture", label: "findings" },
  interventions: { origin: "fixture", label: "fixes and their outcomes" },
  evidence: { origin: "fixture", label: "query evidence" },
  series: { origin: "fixture", label: "hourly readings" },
  daily: { origin: "fixture", label: "daily energy" },
  mv: { origin: "fixture", label: "measured savings" },
  hotel: { origin: "fixture", label: "the hotel tower" },
  annotations: { origin: "fixture", label: "notes and a dismissal" },
};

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
