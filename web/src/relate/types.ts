/**
 * Shapes shared by the exporter (`barid export`), the Relate worker and the UI.
 * The bundle side mirrors `src/barid/export/bundle.py`; keep the two in step.
 */

export interface LoaderTypes {
  vectors: Record<string, number>;
  dates: string[];
  datetimes: string[];
  local_datetimes: string[];
  times: string[];
  local_times: string[];
  durations: string[];
  points: string[];
  /**
   * Temporal keys whose kind differs by entity (an Event's `start` a datetime, an
   * Intervention's a date). Each value travels as `{kind, text}`; absent in older bundles.
   */
  mixed_temporals?: string[];
  /** Keys holding floats: JSON round trips turn 5200.0 into the integer 5200. */
  floats: string[];
}

/** One source a store's Bundle node names: a dataset with its manifest's terms, or an authored file. */
export interface BundleSource {
  id: string;
  kind: "dataset" | "file";
  title?: string;
  homepage?: string;
  citation?: string;
  licence?: string;
  /** Lines the dataset's redistribution terms require wherever its data is shown. */
  attributions?: string[];
}

export interface Provenance {
  source: string;
  licence: string;
  store: string;
  /** Where the licence was read from; absent in bundles exported before the Bundle node. */
  licence_from?: "bundle" | "site" | "export option" | null;
  sources?: BundleSource[];
  /** Every attribution line the sources require, each once. */
  attributions?: string[];
}

export interface Manifest {
  format: string;
  id: string;
  title: string;
  simulated: boolean;
  sample: boolean;
  provenance: Provenance;
  versions: { barid: string; schema: string; relate: string };
  counts: {
    nodes: number;
    relationships: number;
    labels: Record<string, number>;
    types: Record<string, number>;
  };
  store_counts: { labels: Record<string, number>; types: Record<string, number> };
  subset: {
    core: { exported: number; budget: number };
    /** Exported in full, beside the budget: what the browser's search reads. */
    search_entries: { exported: number; total: number };
    points: { exported: number; total: number };
    day_profiles: { exported: number; total: number; days_per_meter: number };
  };
  types: LoaderTypes;
  schema: string[];
  catalog_skipped: Record<string, string>;
  /** Each file's name; `first_view` holds the answers a screen draws before the copy opens (`data/first-view.ts`). */
  files: { nodes: string; relationships: string; catalog: string; series: string; first_view?: string };
  digest: string;
  /** The site's audit pack beside the bundle (`barid audit pack`); absent in bundles exported before it. */
  audit_pack?: AuditPack;
}

/** A site's decision record as one tar file: its ledger, judgments, decisions and outcomes, with their fingerprints. */
export interface AuditPack {
  /** The tar's file name, beside the manifest. */
  file: string;
  format: string;
  bytes: number;
  sha256: string;
  /** The content fingerprint of the store the pack was made from. */
  store_fingerprint: string;
  /** The content fingerprint of the pack's own graph. */
  graph_fingerprint: string;
  /** Ledger events the pack holds. */
  events: number;
  /** The chain's head hash. */
  head: string;
}

export interface DatasetEntry {
  id: string;
  title: string;
  simulated: boolean;
  sample: boolean;
  nodes: number;
  relationships: number;
  digest: string;
}

export interface GraphNode {
  id: string;
  labels: string[];
  props: Record<string, unknown>;
}

export interface GraphRel {
  s: string;
  t: string;
  type: string;
  props: Record<string, unknown>;
}

export interface Graph {
  nodes: GraphNode[];
  rels: GraphRel[];
}

export interface CatalogQuery {
  id: string;
  title: string;
  description: string;
  params: Record<string, string>;
  statement: string;
  fingerprint: string;
  meta: Record<string, unknown>;
}

export interface MeterSeries {
  id: string;
  kind: string | null;
  unit: string | null;
  targets: string[];
  days: [string, number][];
}

export interface MvPoint {
  day: string;
  baseline: number;
  actual: number;
  lower: number | null;
  upper: number | null;
}

/** One building's metered energy of one kind over an annual window. */
export interface AnnualBuilding {
  id: string;
  meters: string[];
  /** Energy over the window, in the entry's unit. */
  kwh: number;
  /** Window days every one of the building's meters covers. */
  days: number;
  floor_area_m2: number | null;
  /** Energy over floor area for the window; only when the meters cover all of it. */
  kwh_per_m2: number | null;
}

/** Each building's energy of one meter kind over the last `days` days of that kind's data. */
export interface AnnualEnergy {
  kind: string;
  unit: string;
  start: string;
  end: string;
  days: number;
  buildings: AnnualBuilding[];
}

export interface Series {
  meters: MeterSeries[];
  /** Absent in bundles exported before annual totals. */
  annual?: AnnualEnergy[];
  mv: MvPoint[];
}

/** Values as Relate's wire envelope encodes them (see the WASM README). */
export interface WireNode {
  kind: "node";
  id: number;
  labels: string[];
  properties: Record<string, WireValue>;
}

export interface WireRelationship {
  kind: "relationship";
  id: number;
  type: string;
  start_node: number;
  end_node: number;
  properties: Record<string, WireValue>;
}

export type WireValue =
  | null
  | boolean
  | number
  | string
  | WireValue[]
  | WireNode
  | WireRelationship
  | { [key: string]: WireValue };

export type Row = Record<string, WireValue>;

export interface QueryResult {
  columns: string[];
  columnTypes: string[];
  rows: Row[];
  /** Engine time reported by Relate for this statement. */
  elapsedMs: number;
  /** Relate's plan (`relate.plan/v1`) when the statement ran under PROFILE or EXPLAIN; null otherwise. */
  plan?: unknown;
}

/** What Relate counted while it ran a statement under PROFILE: its own plan, summed over every operator. */
export interface RunProfile {
  /** Database hits: each node, relationship or property the engine touched. */
  dbHits: number;
  /** Neighbour walks: each time the engine read a node's relationships to extend a path. */
  walks: number;
  /** Operators in the plan. */
  operators: number;
}

/** A catalogue query's result as the explorer uses it. */
export interface RunResult {
  /** The catalogue id that ran. */
  id: string;
  columns: string[];
  /** Rows keyed by column name; read them by name, since a query may gain columns. */
  rows: Row[];
  /** `sha256:` over the canonical JSON of the columns and rows, equal to the Python side's `rows_digest`. */
  digest: string;
  /** Time the engine took to run the statement and return its rows, in ms. */
  ms: number;
  /** What PROFILE counted, when the run was profiled; the rows and digest are those of the plain run. */
  profile?: RunProfile;
  /** `export`: the bundle's first-view answer for this run, shown before the copy ran it (`data/first-view.ts`). */
  origin?: "export";
}

export type Params = Record<string, unknown>;

export type LoadPhase = "engine" | "download" | "schema" | "load" | "seal" | "ready";

export interface LoadProgress {
  phase: LoadPhase;
  done: number;
  total: number;
}

/** How the browser copy is protected against writes. */
export type StorageMode = "opfs" | "memory";

export interface EngineInfo {
  mode: StorageMode;
  /** True when the store was reopened from browser storage instead of reloaded. */
  restored: boolean;
  nodes: number;
  relationships: number;
  loadMs: number;
  totalMs: number;
  engine: string;
  /** Why browser storage was not used, when the store fell back to memory. */
  fallbackReason: string | null;
}
