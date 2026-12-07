/**
 * Load an exported Barid bundle into a Relate database (`@relate/relate-wasm`).
 *
 * The WASM build cannot open a store file; data reaches it only through Cypher. This is a
 * typed port of the loader proven in the Relate capability probes (`graph-loader.js`):
 * nodes and relationships go in as `UNWIND` batches, and properties that JSON cannot carry
 * (dates, datetimes, durations, points, vectors) are rebuilt with Relate's own constructors
 * in the same statement, so queries in the browser see the types the native store has.
 * Floats are rebuilt too: JavaScript numbers lose the distinction, so `5200.0` would
 * otherwise reach Relate as an INTEGER and fail a graph type that declares FLOAT.
 */
import type { Graph, GraphNode, GraphRel, LoaderTypes, Params, Row } from "./types";

/** The slice of `RelateDb` the loader and engine use; tests pass a real instance. */
export interface Database {
  execute(statement: string, paramsJson?: string | null): string;
}

interface Envelope {
  columns: string[];
  columnTypes: string[];
  rows: Row[];
  elapsed_ms: number;
  stats: Record<string, number>;
  error: string | null;
  /** The plan, under PROFILE or EXPLAIN. */
  plan?: unknown;
}

/** An engine error, which Relate reports in the result envelope instead of throwing. */
export class CypherError extends Error {
  readonly statement: string;

  constructor(message: string, statement: string) {
    super(message);
    this.name = "CypherError";
    this.statement = statement;
  }
}

/** Run one statement; the envelope parsed, and its wire text for a digest that keeps each number as written. */
export function runWire(db: Database, statement: string, params?: Params): { envelope: Envelope; wire: string } {
  const wire = db.execute(statement, params ? JSON.stringify(params) : null);
  const envelope = JSON.parse(wire) as Envelope;
  if (envelope.error) throw new CypherError(envelope.error, statement);
  return { envelope, wire };
}

export function run(db: Database, statement: string, params?: Params): Envelope {
  return runWire(db, statement, params).envelope;
}

/** Temporary label so relationship endpoints are matched through one index. */
const STAGING = "_BaridLoad";
const BATCH = 2500;

/**
 * The part of a bundle no first screen reads: the search entries, 384-dimension vectors and all, and their DESCRIBES
 * links. A copy loads the rest first, so the page is ready sooner, and this part right after (`opfs.ts`); search waits
 * for it. Each DESCRIBES link ends at a node of the rest, which carries `Addressable` (the graph type says so).
 */
export const LATER = { label: "SearchEntry", type: "DESCRIBES", ends: "Addressable" } as const;

/** `graph` as the part loaded first and the part loaded later (`LATER`): its nodes, and the relationships from them. */
export function splitLater(graph: Graph): { first: Graph; later: Graph } {
  const laterIds = new Set<string>();
  const first: GraphNode[] = [];
  const later: GraphNode[] = [];
  for (const node of graph.nodes) {
    if (node.labels.includes(LATER.label)) {
      laterIds.add(node.id);
      later.push(node);
    } else first.push(node);
  }
  const firstRels: GraphRel[] = [];
  const laterRels: GraphRel[] = [];
  for (const rel of graph.rels) {
    if (laterIds.has(rel.t)) throw new Error(`A ${rel.type} relationship ends at ${rel.t}, a node loaded later: the loader cannot defer it.`);
    (laterIds.has(rel.s) ? laterRels : firstRels).push(rel);
  }
  return { first: { nodes: first, rels: firstRels }, later: { nodes: later, rels: laterRels } };
}

/**
 * How a load runs: `ends` names the label under which its relationships find their end nodes when those were loaded
 * before (by their key), instead of among the nodes the load itself creates; `batch` is the rows per statement.
 */
export interface LoadOptions {
  ends?: string;
  batch?: number;
}

function quote(name: string): string {
  return "`" + name.replaceAll("`", "``") + "`";
}

const CONSTRUCTORS: [keyof Omit<LoaderTypes, "vectors" | "points" | "floats" | "mixed_temporals">, string][] = [
  ["dates", "date"],
  ["datetimes", "datetime"],
  ["local_datetimes", "localdatetime"],
  ["times", "time"],
  ["local_times", "localtime"],
  ["durations", "duration"],
];

/** The constructors a mixed temporal key can need (durations never mix). */
const TEMPORAL_GROUPS = CONSTRUCTORS.filter(([group]) => group !== "durations");

export function typedKeys(types: LoaderTypes): Set<string> {
  return new Set([
    ...Object.keys(types.vectors),
    ...CONSTRUCTORS.flatMap(([group]) => types[group]),
    ...types.points,
    ...(types.mixed_temporals ?? []),
    ...types.floats,
  ]);
}

/** The `SET` clause that rebuilds typed properties from `row.tp`. */
export function typedSet(variable: string, types: LoaderTypes): string {
  const parts: string[] = [];
  for (const [key, dim] of Object.entries(types.vectors)) {
    const value = `row.tp.${quote(key)}`;
    parts.push(
      `${variable}.${quote(key)} = CASE WHEN ${value} IS NULL THEN NULL ELSE vector(${value}.values, ${String(Math.trunc(dim))}, FLOAT32) END`,
    );
  }
  for (const [group, fn] of CONSTRUCTORS) {
    for (const key of types[group]) parts.push(`${variable}.${quote(key)} = ${fn}(row.tp.${quote(key)})`);
  }
  for (const key of types.mixed_temporals ?? []) {
    // Each value says which temporal constructor rebuilds it: {kind: "dates", text: "2026-03-02"}.
    const value = `row.tp.${quote(key)}`;
    const cases = TEMPORAL_GROUPS.map(([group, fn]) => `WHEN '${group}' THEN ${fn}(${value}.text)`).join(" ");
    parts.push(`${variable}.${quote(key)} = CASE ${value}.kind ${cases} END`);
  }
  for (const key of types.points) {
    const value = `row.tp.${quote(key)}`;
    parts.push(`${variable}.${quote(key)} = CASE WHEN ${value} IS NULL THEN NULL ELSE point(${value}) END`);
  }
  for (const key of types.floats) parts.push(`${variable}.${quote(key)} = toFloat(row.tp.${quote(key)})`);
  return parts.length ? "SET " + parts.join(", ") : "";
}

function split(props: Record<string, unknown>, typed: Set<string>) {
  const plain: Record<string, unknown> = {};
  const tp: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(props)) {
    if (typed.has(key)) tp[key] = value;
    else plain[key] = value;
  }
  return { plain, tp };
}

export interface LoadResult {
  nodes: number;
  relationships: number;
  ms: number;
}

/** One statement of a load; a batch step carries its rows as the `$rows` parameter. */
export interface LoadStep {
  statement: string;
  params?: { rows: Record<string, unknown>[] };
}

/**
 * The statements that load `graph`, in order: a staging index, the node batches, the relationship batches, then
 * the cleanup. Any Relate surface can run them; the parity test replays the same steps through the CLI, so the
 * browser copy and the CLI copy of a bundle are built by identical statements.
 */
export function* loadSteps(graph: Graph, types: LoaderTypes, { ends = STAGING, batch = BATCH }: LoadOptions = {}): Generator<LoadStep> {
  const typed = typedKeys(types);
  yield { statement: `CREATE INDEX baridLoadId IF NOT EXISTS FOR (n:${STAGING}) ON (n.id)` };

  const createNodes = `UNWIND $rows AS row
CREATE (x:${STAGING}:$(row.labels))
SET x = row.props
${typedSet("x", types)}`;
  for (let i = 0; i < graph.nodes.length; i += batch) {
    const rows = graph.nodes.slice(i, i + batch).map((node) => {
      const { plain, tp } = split(node.props, typed);
      return { labels: node.labels, props: plain, tp };
    });
    yield { statement: createNodes, params: { rows } };
  }

  const createRels = `UNWIND $rows AS row
MATCH (a:${STAGING} {id: row.s}), (b:${ends} {id: row.t})
CREATE (a)-[r:$(row.type)]->(b)
SET r = row.props
${typedSet("r", types)}`;
  for (let i = 0; i < graph.rels.length; i += batch) {
    const rows = graph.rels.slice(i, i + batch).map((rel) => {
      const { plain, tp } = split(rel.props, typed);
      return { s: rel.s, t: rel.t, type: rel.type, props: plain, tp };
    });
    yield { statement: createRels, params: { rows } };
  }

  yield { statement: `MATCH (x:${STAGING}) REMOVE x:${STAGING}` };
  yield { statement: "DROP INDEX baridLoadId IF EXISTS" };
}

/**
 * Create every node and relationship of `graph` in `db`.
 * `onProgress(done, total)` counts nodes plus relationships written so far, after each batch.
 */
export function loadGraph(
  db: Database,
  graph: Graph,
  types: LoaderTypes,
  onProgress?: (done: number, total: number) => void,
  options?: LoadOptions,
): LoadResult {
  const started = performance.now();
  const total = graph.nodes.length + graph.rels.length;
  let nodes = 0;
  let relationships = 0;
  for (const step of loadSteps(graph, types, options)) {
    const { stats } = run(db, step.statement, step.params);
    nodes += stats.nodes_created ?? 0;
    relationships += stats.relationships_created ?? 0;
    if (step.params) onProgress?.(nodes + relationships, total);
  }
  return { nodes, relationships, ms: performance.now() - started };
}

/** Parse JSONL text (one JSON value per line). */
export function parseJsonl<T>(text: string): T[] {
  const rows: T[] = [];
  for (const line of text.split("\n")) {
    if (line.trim()) rows.push(JSON.parse(line) as T);
  }
  return rows;
}
