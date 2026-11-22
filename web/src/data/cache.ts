/**
 * Results of Cypher statements already run against the current store, shared by every
 * view, plus a session log of what ran and how long Relate took. Keys include the bundle
 * digest, so switching store never serves stale rows.
 */
import type { Params, QueryResult } from "@/relate/types";

export interface CacheEntry {
  status: "loading" | "done" | "error";
  result?: QueryResult;
  error?: Error;
}

export interface LogEntry {
  seq: number;
  statement: string;
  params: Params;
  elapsedMs: number | null;
  rows: number | null;
  error: string | null;
  at: number;
}

const LOG_LIMIT = 200;

/** Stable JSON for cache keys: object keys sorted, so {a, b} and {b, a} match. */
export function stableStringify(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stableStringify).join(",")}]`;
  if (value && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>).sort(([a], [b]) => a.localeCompare(b));
    return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${stableStringify(v)}`).join(",")}}`;
  }
  return JSON.stringify(value === undefined ? null : value);
}

export class QueryCache {
  private entries = new Map<string, CacheEntry>();
  private log: LogEntry[] = [];
  private seq = 0;
  private readonly listeners = new Set<() => void>();

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  get(key: string): CacheEntry | undefined {
    return this.entries.get(key);
  }

  history = (): LogEntry[] => this.log;

  /** Run `statement` once per key; later callers share the same result. */
  load(key: string, statement: string, params: Params, run: () => Promise<QueryResult>) {
    if (this.entries.has(key)) return;
    this.entries.set(key, { status: "loading" });
    this.notify();
    run().then(
      (result) => {
        this.entries.set(key, { status: "done", result });
        this.record(statement, params, result, null);
      },
      (error: unknown) => {
        const err = error instanceof Error ? error : new Error(String(error));
        this.entries.set(key, { status: "error", error: err });
        this.record(statement, params, null, err);
      },
    );
  }

  /** Log a statement run outside the cache (the console runs every request fresh). */
  record(statement: string, params: Params, result: QueryResult | null, error: Error | null) {
    this.seq += 1;
    const entry: LogEntry = {
      seq: this.seq,
      statement,
      params,
      elapsedMs: result?.elapsedMs ?? null,
      rows: result?.rows.length ?? null,
      error: error?.message ?? null,
      at: Date.now(),
    };
    this.log = [entry, ...this.log].slice(0, LOG_LIMIT);
    this.notify();
  }

  clear() {
    this.entries = new Map();
    this.notify();
  }

  private notify() {
    for (const listener of this.listeners) listener();
  }
}
