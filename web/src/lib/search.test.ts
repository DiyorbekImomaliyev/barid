/**
 * Search parity: the browser makes `agent_search`'s parameters from a person's words as `barid.agent.search` does,
 * and Relate WASM, running the statement on the committed bundle as the visitor's copy does, returns the rows the
 * native engine returned on the store (`scripts/search_parity.py`, checked by `tests/agent/test_search_parity.py`).
 */
import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { Catalogue } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import { LATER, loadGraph, splitLater } from "@/relate/loader";
import type { CatalogQuery, Row } from "@/relate/types";
import { bundle, newDb } from "@/test/relate";

import { blake2b64, bucketOf, embed, searchParams, sharedWords, terms, type SearchKind } from "./search";

interface Expected {
  limit: number;
  buckets: { feature: string; index: number; sign: number }[];
  sites: Record<
    string,
    {
      entries: number;
      queries: { text: string; kinds?: SearchKind[]; words: string; vector: [number, number][]; rows: Row[] }[];
    }
  >;
}

const REPO = new URL("../../../", import.meta.url);
const expected = JSON.parse(readFileSync(new URL("tests/agent/fixtures/search_parity.json", REPO), "utf8")) as Expected;
const nonZero = (vector: number[]) => vector.flatMap((x, i): [number, number][] => (x ? [[i, x]] : []));

describe("the words and their vector", () => {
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

  it("splits words as Relate's full-text index does", () => {
    expect(terms("HTL-Z1108-FCU: Low ΔT, (valve) 26.7°C")).toEqual(["htl", "z1108", "fcu", "low", "δt", "valve", "26", "7", "c"]);
    expect(terms('"AND" OR (NOT) -x^2')).toEqual(["and", "or", "not", "x", "2"]);
    expect(terms("snake_case")).toEqual(["snake", "case"]);
  });

  it("makes Python's words and vector, to the last digit, for every query of the fixture", () => {
    for (const site of Object.values(expected.sites)) {
      for (const q of site.queries) {
        const params = searchParams(q.text, q.kinds ?? null, expected.limit);
        expect(params.text, q.text).toBe(q.words);
        expect(nonZero(params.vector), q.text).toEqual(q.vector);
      }
    }
    expect(embed("-- !").every((x) => x === 0)).toBe(true);
  });

  it("offers a recorded question that shares a word", () => {
    expect(sharedWords("Library AHU-2", "Why is the library's AHU 2 cooling at night?")).toBe(3);
    expect(sharedWords("pool", "Why is the library's AHU 2 cooling at night?")).toBe(0);
  });
});

describe.each(Object.entries(expected.sites))("search parity on %s", (site, want) => {
  const { manifest, graph } = bundle(site);
  const queries = (JSON.parse(readFileSync(new URL(`web/public/data/${site}/catalog.json`, REPO), "utf8")) as { queries: CatalogQuery[] }).queries;
  const db = newDb();
  // As the visitor's copy loads it: the bundle without its search entries, then the entries (`opfs.ts`).
  const { first, later } = splitLater(graph);
  prepareStore(db, manifest.schema, first, manifest.types);
  loadGraph(db, later, manifest.types, undefined, { ends: LATER.ends, batch: 250 });
  const catalogue = new Catalogue(new Engine(db, "memory"), queries);

  it("holds the store's search entries (else the bundle is stale: run `make web-data`)", () => {
    expect(graph.nodes.filter((n) => n.labels.includes("SearchEntry")).length).toBe(want.entries);
  });

  it("returns the native engine's rows, in its order, from the browser's own parameters", async () => {
    for (const q of want.queries) {
      const run = await catalogue.run("agent_search", searchParams(q.text, q.kinds ?? null, expected.limit));
      expect(run.rows, q.text).toEqual(q.rows);
    }
  });

  // A timing is measured alone: `npm test` runs this one by itself after the suite, where the other test files'
  // engines do not share the processor with it.
  it.runIf(process.env.BARID_TIMING === "1")("answers a query in under 100 ms on the copy", async () => {
    // The engine's own time, the best of three runs of each query, so a busy machine does not decide it.
    const best: number[] = [];
    for (const q of want.queries) {
      const params = searchParams(q.text, q.kinds ?? null, expected.limit);
      const runs: number[] = [];
      for (let i = 0; i < 3; i++) runs.push((await catalogue.run("agent_search", params)).ms);
      best.push(Math.min(...runs));
    }
    best.sort((a, b) => a - b);
    // Under 100 ms on an ordinary laptop; GitHub's shared two-core runners take about twice as long.
    expect(best[Math.floor(best.length / 2)]).toBeLessThan(process.env.CI ? 250 : 100);
  });
});
