/**
 * Search parity: the browser's port ranks a site's corpus as `barid.agent.search` does. The corpus is read from the
 * committed bundle in Relate WASM, as the visitor's copy reads it; Python ranked the same rows from the store and
 * recorded the hits (`scripts/search_parity.py`, checked by `tests/agent/test_search_parity.py`).
 */
import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { Catalogue } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery } from "@/relate/types";
import { bundle, newDb } from "@/test/relate";

import { blake2b64, bucketOf, documentOf, fuse, SearchIndex, sparse, terms } from "./search";

interface Expected {
  limit: number;
  buckets: { feature: string; index: number; sign: number }[];
  sparse: { text: string; vector: [number, number][] }[];
  sites: Record<
    string,
    {
      corpus: { rows: number; digest: string };
      queries: { text: string; kinds?: string[]; hits: { id: string; kind: string; rrf: number; words_rank: number | null; vector_rank: number | null }[] }[];
    }
  >;
}

const REPO = new URL("../../../", import.meta.url);
const expected = JSON.parse(readFileSync(new URL("tests/agent/fixtures/search_parity.json", REPO), "utf8")) as Expected;

describe("the hashed word pieces", () => {
  it("BLAKE2b with an 8-byte digest gives the RFC 7693 answers", () => {
    // Python's hashlib.blake2b(data, digest_size=8).hexdigest(): empty, short, more than one block, exactly two.
    const hex = ([hi, lo]: [number, number]) => hi.toString(16).padStart(8, "0") + lo.toString(16).padStart(8, "0");
    expect(hex(blake2b64(""))).toBe("e4a6a0577479b2b4");
    expect(hex(blake2b64("abc"))).toBe("d8bb14d833d59559");
    expect(hex(blake2b64("x".repeat(200)))).toBe("56304c0e1b76a18d");
    expect(hex(blake2b64("y".repeat(256)))).toBe("ebeb8cd3ce065583");
  });

  it("puts each feature in Python's bucket with Python's sign", () => {
    for (const b of expected.buckets) expect(bucketOf(b.feature), b.feature).toEqual([b.index, b.sign]);
  });

  it("makes Python's unit vector of a text", () => {
    for (const s of expected.sparse) {
      const vector = [...sparse(s.text)].sort((a, b) => a[0] - b[0]);
      expect(vector.map(([i]) => i)).toEqual(s.vector.map(([i]) => i));
      vector.forEach(([, x], k) => {
        expect(x).toBeCloseTo(s.vector[k]?.[1] ?? Number.NaN, 14);
      });
    }
  });

  it("splits words as Relate's full-text index does", () => {
    expect(terms("HTL-Z1108-FCU: Low ΔT, (valve) 26.7°C")).toEqual(["htl", "z1108", "fcu", "low", "δt", "valve", "26", "7", "c"]);
    expect(terms("snake_case")).toEqual(["snake", "case"]);
  });

  it("fuses by reciprocal rank", () => {
    const fused = fuse([
      ["a", "b"],
      ["b", "c"],
    ]);
    expect(fused.get("b")).toBeCloseTo(1 / 62 + 1 / 61, 15);
    expect(fused.get("c")).toBeCloseTo(1 / 62, 15);
  });
});

describe.each(Object.entries(expected.sites))("search parity on %s", (site, want) => {
  const { manifest, graph } = bundle(site);
  const queries = (JSON.parse(readFileSync(new URL(`web/public/data/${site}/catalog.json`, REPO), "utf8")) as { queries: CatalogQuery[] }).queries;
  const db = newDb();
  prepareStore(db, manifest.schema, graph, manifest.types);
  const catalogue = new Catalogue(new Engine(db, "memory"), queries);
  const corpus = catalogue.run("agent_search_corpus", {});

  it("reads the corpus Python ranked (else the bundle is stale: run `make web-data`)", async () => {
    const run = await corpus;
    expect(run.rows.length).toBe(want.corpus.rows);
    expect(run.digest).toBe(want.corpus.digest);
  });

  it("returns Python's hits, in Python's order, with Python's ranks", async () => {
    const index = new SearchIndex((await corpus).rows.map(documentOf));
    for (const q of want.queries) {
      const got = index.search(q.text, q.kinds ?? null, expected.limit);
      expect(
        got.map((h) => [h.id, h.kind, h.wordsRank, h.vectorRank]),
        q.text,
      ).toEqual(q.hits.map((h) => [h.id, h.kind, h.words_rank, h.vector_rank]));
      got.forEach((h, i) => {
        expect(Math.abs(h.rrf - (q.hits[i]?.rrf ?? 0)), `${q.text}: ${h.id}`).toBeLessThan(5e-7);
      });
    }
  });

  it("answers a query in well under 100 ms once the index is built", async () => {
    const index = new SearchIndex((await corpus).rows.map(documentOf));
    const started = performance.now();
    for (const q of want.queries) index.search(q.text, q.kinds ?? null, expected.limit);
    expect((performance.now() - started) / want.queries.length).toBeLessThan(100);
  });
});
