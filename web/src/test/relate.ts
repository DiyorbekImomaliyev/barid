/**
 * Test harness: the real Relate WASM engine under Node, loaded with the committed sample
 * bundle (`public/data/sample`, produced by `barid export --sample`).
 */
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

import { initSync, RelateDb } from "@relate/relate-wasm";

import { parseJsonl } from "@/relate/loader";
import type { Graph, GraphNode, GraphRel, Manifest } from "@/relate/types";

const require = createRequire(import.meta.url);
let initialised = false;

export function newDb(): RelateDb {
  if (!initialised) {
    initSync({ module: readFileSync(require.resolve("@relate/relate-wasm/relate_bg.wasm")) });
    initialised = true;
  }
  return new RelateDb();
}

const SAMPLE = new URL("../../public/data/sample/", import.meta.url);

function read(name: string): string {
  return readFileSync(fileURLToPath(new URL(name, SAMPLE)), "utf8");
}

export function sampleBundle(): { manifest: Manifest; graph: Graph } {
  const manifest = JSON.parse(read("manifest.json")) as Manifest;
  return {
    manifest,
    graph: {
      nodes: parseJsonl<GraphNode>(read(manifest.files.nodes)),
      rels: parseJsonl<GraphRel>(read(manifest.files.relationships)),
    },
  };
}
