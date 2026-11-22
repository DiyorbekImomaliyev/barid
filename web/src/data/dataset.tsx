/**
 * The store being explored: which bundle is selected, its manifest, catalogue and chart
 * series, and the Relate worker that holds it. Views read it through `useDataset` and
 * query it through `useCypher`.
 */
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { RelateClient } from "@/relate/client";
import type { CatalogQuery, DatasetEntry, EngineInfo, LoadProgress, Manifest, Params, Series } from "@/relate/types";

import { QueryCache } from "./cache";
import { DatasetContext, type DatasetContextValue, type DatasetStatus } from "./context";

const SELECTED_KEY = "barid-dataset";
const dataUrl = (path: string) => new URL(`data/${path}`, document.baseURI).href;

async function fetchJson<T>(url: string): Promise<T> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Could not load ${new URL(url).pathname} (HTTP ${String(response.status)}).`);
  return (await response.json()) as T;
}

function initialSelection(): string | null {
  const fromUrl = new URLSearchParams(location.hash.split("?")[1] ?? "").get("dataset");
  if (fromUrl) return fromUrl;
  try {
    return localStorage.getItem(SELECTED_KEY);
  } catch {
    return null;
  }
}

interface Loaded {
  manifest: Manifest | null;
  catalog: CatalogQuery[];
  series: Series | null;
  status: DatasetStatus;
  progress: LoadProgress | null;
  info: EngineInfo | null;
  error: Error | null;
  client: RelateClient | null;
}

const EMPTY: Loaded = {
  manifest: null,
  catalog: [],
  series: null,
  status: "loading",
  progress: null,
  info: null,
  error: null,
  client: null,
};

export function DatasetProvider({ children }: { children: ReactNode }) {
  const [datasets, setDatasets] = useState<DatasetEntry[]>([]);
  const [wanted, setWanted] = useState<string | null>(initialSelection);
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<Loaded>(EMPTY);
  const [cache] = useState(() => new QueryCache());

  const selected = datasets.find((d) => d.id === wanted)?.id ?? datasets[0]?.id ?? null;

  useEffect(() => {
    fetchJson<{ datasets: DatasetEntry[] }>(dataUrl("index.json")).then(
      (index) => setDatasets(index.datasets),
      (error: unknown) => setLoaded({ ...EMPTY, status: "error", error: error instanceof Error ? error : new Error(String(error)) }),
    );
  }, [attempt]);

  useEffect(() => {
    if (!selected) return;
    let live = true;
    const client = new RelateClient();
    const base = dataUrl(`${selected}/`);
    const update = (patch: Partial<Loaded>) => {
      if (live) setLoaded((previous) => ({ ...previous, ...patch }));
    };
    (async () => {
      const manifest = await fetchJson<Manifest>(new URL("manifest.json", base).href);
      const [catalog, series] = await Promise.all([
        fetchJson<{ queries: CatalogQuery[] }>(new URL(manifest.files.catalog, base).href),
        fetchJson<Series>(new URL(manifest.files.series, base).href),
      ]);
      cache.clear();
      update({ ...EMPTY, manifest, catalog: catalog.queries, series, client });
      const info = await client.open(manifest, base, (progress) => update({ progress }));
      update({ status: "ready", info, progress: null });
    })().catch((error: unknown) => {
      update({ status: "error", error: error instanceof Error ? error : new Error(String(error)) });
    });
    return () => {
      live = false;
      client.dispose();
    };
  }, [selected, attempt, cache]);

  const select = useCallback((id: string) => {
    try {
      localStorage.setItem(SELECTED_KEY, id);
    } catch {
      // A private window may refuse storage; the selection still applies to this visit.
    }
    setLoaded(EMPTY);
    setWanted(id);
  }, []);

  const retry = useCallback(() => {
    setLoaded(EMPTY);
    setAttempt((n) => n + 1);
  }, []);

  const { client } = loaded;
  const run = useCallback(
    (statement: string, params: Params = {}) => {
      if (!client) return Promise.reject(new Error("The store is still loading."));
      return client.query(statement, params);
    },
    [client],
  );

  const value = useMemo<DatasetContextValue>(
    () => ({ datasets, selected, ...loaded, select, retry, run, cache }),
    [datasets, selected, loaded, select, retry, run, cache],
  );
  return <DatasetContext value={value}>{children}</DatasetContext>;
}
