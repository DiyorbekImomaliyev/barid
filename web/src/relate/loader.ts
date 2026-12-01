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
import type { Graph, LoaderTypes, Params, Row } from "./types";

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
export function* loadSteps(graph: Graph, types: LoaderTypes): Generator<LoadStep> {
  const typed = typedKeys(types);
  yield { statement: `CREATE INDEX baridLoadId IF NOT EXISTS FOR (n:${STAGING}) ON (n.id)` };

  const createNodes = `UNWIND $rows AS row
CREATE (x:${STAGING}:$(row.labels))
SET x = row.props
${typedSet("x", types)}`;
  for (let i = 0; i < graph.nodes.length; i += BATCH) {
    const rows = graph.nodes.slice(i, i + BATCH).map((node) => {
      const { plain, tp } = split(node.props, typed);
      return { labels: node.labels, props: plain, tp };
    });
    yield { statement: createNodes, params: { rows } };
  }

  const createRels = `UNWIND $rows AS row
MATCH (a:${STAGING} {id: row.s}), (b:${STAGING} {id: row.t})
CREATE (a)-[r:$(row.type)]->(b)
SET r = row.props
${typedSet("r", types)}`;
  for (let i = 0; i < graph.rels.length; i += BATCH) {
    const rows = graph.rels.slice(i, i + BATCH).map((rel) => {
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
): LoadResult {
  const started = performance.now();
  const total = graph.nodes.length + graph.rels.length;
  let nodes = 0;
  let relationships = 0;
  for (const step of loadSteps(graph, types)) {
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
