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

export interface Manifest {
  format: string;
  id: string;
  title: string;
  simulated: boolean;
  sample: boolean;
  provenance: { source: string; licence: string; store: string };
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
    points: { exported: number; total: number };
    day_profiles: { exported: number; total: number; days_per_meter: number };
  };
  types: LoaderTypes;
  schema: string[];
  catalog_skipped: Record<string, string>;
  files: { nodes: string; relationships: string; catalog: string; series: string };
  digest: string;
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

export interface Series {
  meters: MeterSeries[];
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
