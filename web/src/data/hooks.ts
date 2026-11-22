/** Hooks over the dataset context: the store, its query results and the session log. */
import { use, useEffect, useSyncExternalStore } from "react";

import type { Params, QueryResult } from "@/relate/types";

import { stableStringify, type LogEntry } from "./cache";
import { DatasetContext, type DatasetContextValue } from "./context";

export function useDataset(): DatasetContextValue {
  const value = use(DatasetContext);
  if (!value) throw new Error("useDataset must be used inside <DatasetProvider>.");
  return value;
}

export interface CypherState {
  result: QueryResult | undefined;
  error: Error | undefined;
  loading: boolean;
}

/** Run a read-only statement against the loaded store; `null` skips it. Results are shared. */
export function useCypher(statement: string | null, params: Params = {}): CypherState {
  const { status, manifest, run, cache } = useDataset();
  const paramsKey = stableStringify(params);
  const key = statement && status === "ready" && manifest ? `${manifest.digest}\u0000${statement}\u0000${paramsKey}` : null;
  const entry = useSyncExternalStore(cache.subscribe, () => (key ? cache.get(key) : undefined));

  useEffect(() => {
    if (!key || !statement) return;
    const parsed = JSON.parse(paramsKey) as Params;
    cache.load(key, statement, parsed, () => run(statement, parsed));
  }, [key, statement, paramsKey, run, cache]);

  return {
    result: entry?.result,
    error: entry?.error,
    loading: status !== "error" && (!entry || entry.status === "loading"),
  };
}

export function useQueryLog(): LogEntry[] {
  const { cache } = useDataset();
  return useSyncExternalStore(cache.subscribe, cache.history);
}
