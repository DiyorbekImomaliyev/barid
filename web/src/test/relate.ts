/**
 * Test harness: the real Relate WASM engine under Node, loaded with the committed bundles
 * (`public/data/<id>`, produced by `barid export`; `sample` by `barid export --sample`).
 */
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

import { initSync, RelateDb } from "@relate/relate-wasm";

import { parseJsonl } from "@/relate/loader";
import type { DatasetEntry, Graph, GraphNode, GraphRel, Manifest, Series } from "@/relate/types";

const require = createRequire(import.meta.url);
let initialised = false;

export function newDb(): RelateDb {
  if (!initialised) {
    initSync({ module: readFileSync(require.resolve("@relate/relate-wasm/relate_bg.wasm")) });
    initialised = true;
  }
  return new RelateDb();
}

const DATA = new URL("../../public/data/", import.meta.url);

function read(path: string): string {
  return readFileSync(fileURLToPath(new URL(path, DATA)), "utf8");
}

/** Every site bundle the explorer lists; the portfolio, which adds the sites up, is listed beside them (`portfolioEntry`). */
export function bundleIndex(): DatasetEntry[] {
  return (JSON.parse(read("index.json")) as { datasets: (DatasetEntry & { portfolio?: boolean })[] }).datasets.filter((d) => !d.portfolio);
}

/** The portfolio bundle's entry in the index, or null when none is published. */
export function portfolioEntry(): DatasetEntry | null {
  return (JSON.parse(read("index.json")) as { datasets: (DatasetEntry & { portfolio?: boolean })[] }).datasets.find((d) => d.portfolio) ?? null;
}

export function bundle(id: string): { manifest: Manifest; graph: Graph } {
  const manifest = JSON.parse(read(`${id}/manifest.json`)) as Manifest;
  return {
    manifest,
    graph: {
      nodes: parseJsonl<GraphNode>(read(`${id}/${manifest.files.nodes}`)),
      rels: parseJsonl<GraphRel>(read(`${id}/${manifest.files.relationships}`)),
    },
  };
}

/** A bundle's pre-aggregated chart series. */
export function bundleSeries(id: string, manifest: Manifest): Series {
  return JSON.parse(read(`${id}/${manifest.files.series}`)) as Series;
}

export function sampleBundle(): { manifest: Manifest; graph: Graph } {
  return bundle("sample");
}
