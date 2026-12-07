/**
 * The first view answers as the copy does: every answer a bundle's `first-view.json` holds is run on the bundle loaded
 * as the visitor's copy loads it (`relate/opfs.ts`: the graph, then its search entries), and must return the same rows
 * and digest. A difference here would show in the browser as the console warning `commands.ts` raises.
 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { Catalogue, isQueryId } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import { LATER, loadGraph, splitLater } from "@/relate/loader";
import type { CatalogQuery } from "@/relate/types";
import { bundle, bundleIndex, newDb } from "@/test/relate";

import { FIRST_VIEW_FORMAT, runKey, type FirstViewAnswer } from "./first-view";

const DATA = new URL("../../public/data/", import.meta.url);
const read = (path: string) => readFileSync(fileURLToPath(new URL(path, DATA)), "utf8");

const sites = bundleIndex()
  .map((entry) => ({ id: entry.id, ...bundle(entry.id) }))
  .filter(({ manifest }) => manifest.files.first_view);

describe("first-view runs", () => {
  it("are keyed by query and canonical parameters, whatever the order of the keys", () => {
    expect(runKey("agent_inbox", { limit: 500, building: null })).toBe(runKey("agent_inbox", { building: null, limit: 500 }));
    expect(runKey("agent_inbox", { building: null, limit: 500 })).not.toBe(runKey("agent_inbox", { building: null, limit: 50 }));
  });

  it("are answered for both sites", () => {
    expect(sites.map((s) => s.id).sort()).toEqual(["qa-doh-campus", "qa-doh-hotel"]);
  });
});

describe.each(sites)("the first view of $id", ({ id, manifest, graph }) => {
  const file = JSON.parse(read(`${id}/${String(manifest.files.first_view)}`)) as { format: number; bundle: string; answers: FirstViewAnswer[] };
  const queries = (JSON.parse(read(`${id}/${manifest.files.catalog}`)) as { queries: CatalogQuery[] }).queries;
  const db = newDb();
  const { first, later } = splitLater(graph);
  prepareStore(db, manifest.schema, first, manifest.types);
  loadGraph(db, later, manifest.types, undefined, { ends: LATER.ends });
  const catalogue = new Catalogue(new Engine(db, "memory"), queries);

  it("belongs to this bundle", () => {
    expect(file.format).toBe(FIRST_VIEW_FORMAT);
    expect(file.bundle).toBe(manifest.digest);
    expect(new Set(file.answers.map((a) => runKey(a.query, a.params))).size).toBe(file.answers.length);
  });

  it.each(file.answers.map((a) => [`${a.query} ${JSON.stringify(a.params)}`, a] as const))("answers %s as the copy does", async (_, answer) => {
    expect(isQueryId(answer.query)).toBe(true);
    const run = await catalogue.run(answer.query, answer.params);
    expect(run.digest).toBe(answer.digest);
    expect(run.columns).toEqual(answer.columns);
    expect(run.rows).toEqual(answer.rows);
  });
});
