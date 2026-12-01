import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { Catalogue } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery, RunResult } from "@/relate/types";
import { fixtureFetch } from "@/test/fixtures";
import { bundle, newDb } from "@/test/relate";

import { composeSource } from "./fields/compose";
import { FIELDS, type FieldRegistry } from "./fields/registry";
import { DataError, type Dataset } from "./source";
import { fixtureReader } from "./source-fixture";
import { asDataError, READ, relateReader, RelateSession, SITE, type Connection, type FieldQueries } from "./source-wasm";

const online = () => true;

let catalogue: Catalogue | undefined;

/** The site's bundle in a real engine, served the way the worker serves it; loaded once, since it is only read. */
function engineConnection(): Connection {
  if (!catalogue) {
    const { manifest, graph } = bundle(SITE);
    const db = newDb();
    prepareStore(db, manifest.schema, graph, manifest.types);
    const file = fileURLToPath(new URL(`../../public/data/${SITE}/catalog.json`, import.meta.url));
    catalogue = new Catalogue(new Engine(db, "memory"), (JSON.parse(readFileSync(file, "utf8")) as { queries: CatalogQuery[] }).queries);
  }
  const loaded = catalogue;
  return { alive: true, run: (query, params) => loaded.run(query, params) };
}

/** A registry and reader that also serve `meta` from a catalogue query, to drive the seam end to end. */
const metaFromStore: FieldRegistry = { ...FIELDS, meta: { origin: "relate", query: "agent_store_horizon", label: "the as-of time" } };
const metaReader: FieldQueries = {
  ...READ,
  meta: {
    query: "agent_store_horizon",
    params: {},
    shape: ({ rows }) => {
      const last = rows[0]?.last_day;
      if (typeof last !== "string") throw new Error("no last day");
      return { as_of: last, exported_at: last, stores: [SITE] };
    },
  },
};

function load(session: Pick<RelateSession, "run">): Promise<Dataset> {
  const fixture = fixtureReader({ fetch: fixtureFetch().fetch, online });
  return composeSource({ fixture, relate: relateReader({ session, read: metaReader, registry: metaFromStore }) }, metaFromStore).load();
}

describe("Relate source", () => {
  it("serves a field from its catalogue query in the engine, beside the fixture fields", async () => {
    const session = new RelateSession(() => Promise.resolve(engineConnection()), online);
    const data = await load(session);
    expect(data.meta.as_of).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(data.faults.length).toBeGreaterThan(0);
  });

  it("serves Explore's fields from their catalogue queries", () => {
    expect(Object.fromEntries(Object.entries(READ).map(([field, spec]) => [field, spec.query]))).toEqual({
      campus: "web_explore_campus",
      faults: "web_explore_faults",
      rules: "web_explore_rules",
    });
  });

  it("fails a field whose registry entry and reader name different queries", async () => {
    const session = new RelateSession(() => Promise.resolve(engineConnection()), online);
    const wrong: FieldQueries = { meta: { query: "mv_outcomes", params: { limit: 1 }, shape: () => ({ as_of: "", exported_at: "", stores: [] }) } };
    const read = relateReader({ session, read: wrong, registry: metaFromStore });
    await expect(read("meta")).rejects.toThrow(/no catalogue reader/);
  });

  it("reports rows that do not make the field as invalid data", async () => {
    const empty: RunResult = { id: "agent_store_horizon", columns: ["first_day", "last_day"], rows: [], digest: "sha256:0", ms: 0 };
    const session = { run: () => Promise.resolve(empty) };
    await expect(load(session)).rejects.toMatchObject({ name: "DataError", kind: "invalid" });
  });
});

describe("Relate session states", () => {
  const stopped = Object.assign(new Error("The graph engine gave no answer within 20 s."), { name: "WorkerStopped" });

  it("shows an engine that cannot start as the error state, and starts again on the next try", async () => {
    let attempts = 0;
    const session = new RelateSession(() => {
      attempts += 1;
      return attempts === 1 ? Promise.reject(stopped) : Promise.resolve(engineConnection());
    }, online);
    await expect(load(session)).rejects.toMatchObject({ kind: "unreachable", message: stopped.message });
    expect((await load(session)).meta.stores).toEqual([SITE]);
    expect(attempts).toBe(2);
  });

  it("shows a failing query as invalid data and keeps the engine", async () => {
    let attempts = 0;
    const failing: Connection = { alive: true, run: () => Promise.reject(Object.assign(new Error("Variable `x` not defined"), { name: "CypherError" })) };
    const session = new RelateSession(() => {
      attempts += 1;
      return Promise.resolve(failing);
    }, online);
    await expect(load(session)).rejects.toMatchObject({ kind: "invalid" });
    await expect(load(session)).rejects.toThrow(/could not answer/);
    expect(attempts).toBe(1);
  });

  it("replaces an engine that stopped since the last query", async () => {
    const dead: Connection = { alive: false, run: () => Promise.reject(stopped) };
    const connections = [dead, engineConnection()];
    const session = new RelateSession(() => Promise.resolve(connections.shift() ?? dead), online);
    expect((await load(session)).meta.stores).toEqual([SITE]);
  });

  it("keeps the loading state while the engine starts", async () => {
    const session = new RelateSession(() => new Promise<Connection>(() => undefined), online);
    const settled = await Promise.race([load(session).then(() => "settled"), new Promise((r) => setTimeout(() => r("loading"), 50))]);
    expect(settled).toBe("loading");
  });

  it("names offline, unreachable and invalid as the screens do", () => {
    const fetchError = Object.assign(new Error("Could not fetch /data/qa-doh-campus/nodes.jsonl."), { name: "FetchError" });
    expect(asDataError(fetchError, () => false).kind).toBe("offline");
    expect(asDataError(fetchError, online).kind).toBe("unreachable");
    expect(asDataError(stopped, online).kind).toBe("unreachable");
    expect(asDataError(new Error("semantic error"), online).kind).toBe("invalid");
    const given = new DataError("offline", "offline");
    expect(asDataError(given, online)).toBe(given);
  });
});
