/**
 * Query execution over a loaded Barid store, independent of where it runs.
 *
 * The worker owns the `RelateDb`; this module holds the logic so tests can drive it with
 * a real engine under Node. Every statement runs with JSON parameters, never with values
 * spliced into the text.
 */
import { checkReadOnly } from "./guard";
import { CypherError, loadGraph, run, runWire, type Database, type LoadResult } from "./loader";
import type { Graph, LoaderTypes, Params, QueryResult, StorageMode } from "./types";

/** Write counters in a Relate result envelope; any non-zero value means the graph changed. */
const WRITE_COUNTERS = [
  "nodes_created",
  "nodes_deleted",
  "relationships_created",
  "relationships_deleted",
  "properties_set",
  "labels_added",
  "labels_removed",
  "indexes_added",
  "indexes_removed",
  "constraints_added",
  "constraints_removed",
];

export class ReadOnlyError extends CypherError {
  constructor(reason: string, statement: string) {
    super(`The explorer is read-only: ${reason}.`, statement);
    this.name = "ReadOnlyError";
  }
}

/** Apply the bundle's schema (graph type first, then indexes) and load its graph. */
export function prepareStore(
  db: Database,
  schema: readonly string[],
  graph: Graph,
  types: LoaderTypes,
  onProgress?: (done: number, total: number) => void,
): LoadResult {
  for (const statement of schema) run(db, statement);
  return loadGraph(db, graph, types, onProgress);
}

export function countGraph(db: Database): { nodes: number; relationships: number } {
  const row = run(db, "MATCH (n) WITH count(n) AS nodes OPTIONAL MATCH ()-[r]->() RETURN nodes, count(r) AS relationships").rows[0];
  return { nodes: Number(row?.nodes ?? 0), relationships: Number(row?.relationships ?? 0) };
}

export class Engine {
  readonly mode: StorageMode;
  private readonly db: Database;
  private readonly restore: () => void;

  /**
   * @param mode    `opfs`: the store was reopened read-only, so Relate refuses writes itself.
   *                `memory`: a writable in-memory store, guarded here instead.
   * @param restore reloads the in-memory store if a statement ever changed it.
   */
  constructor(db: Database, mode: StorageMode, restore: () => void = () => undefined) {
    this.db = db;
    this.mode = mode;
    this.restore = restore;
  }

  query(statement: string, params: Params = {}): QueryResult {
    return this.read(statement, params).result;
  }

  /** A read with its wire text, which a digest needs (see `digest.ts`). */
  read(statement: string, params: Params = {}): { result: QueryResult; wire: string } {
    if (this.mode === "memory") {
      const verdict = checkReadOnly(statement);
      if (!verdict.ok) throw new ReadOnlyError(verdict.reason ?? "this statement would write", statement);
    }
    const { envelope, wire } = runWire(this.db, statement, params);
    if (this.mode === "memory" && WRITE_COUNTERS.some((key) => (envelope.stats[key] ?? 0) > 0)) {
      this.restore();
      throw new ReadOnlyError("the statement changed the graph, so it was reloaded from the bundle", statement);
    }
    const result = { columns: envelope.columns, columnTypes: envelope.columnTypes, rows: envelope.rows, elapsedMs: envelope.elapsed_ms, plan: envelope.plan ?? null };
    return { result, wire };
  }
}
