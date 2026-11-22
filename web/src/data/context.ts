/** The dataset context object, kept apart from its provider so hooks can import it alone. */
import { createContext } from "react";

import type { CatalogQuery, DatasetEntry, EngineInfo, LoadProgress, Manifest, Params, QueryResult, Series } from "@/relate/types";

import type { QueryCache } from "./cache";

export type DatasetStatus = "loading" | "ready" | "error";

export interface DatasetContextValue {
  datasets: DatasetEntry[];
  selected: string | null;
  manifest: Manifest | null;
  catalog: CatalogQuery[];
  series: Series | null;
  status: DatasetStatus;
  progress: LoadProgress | null;
  info: EngineInfo | null;
  error: Error | null;
  select: (id: string) => void;
  retry: () => void;
  run: (statement: string, params?: Params) => Promise<QueryResult>;
  cache: QueryCache;
}

export const DatasetContext = createContext<DatasetContextValue | null>(null);
