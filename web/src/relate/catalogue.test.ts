import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { bundle, bundleIndex, newDb } from "@/test/relate";

import { Catalogue, CatalogueError, checkParams, PARAMS } from "./catalogue";
import { Engine, prepareStore } from "./engine";
import type { CatalogQuery } from "./types";

function catalogueOf(id: string): CatalogQuery[] {
  const file = new URL(`../../public/data/${id}/catalog.json`, import.meta.url);
  return (JSON.parse(readFileSync(fileURLToPath(file), "utf8")) as { queries: CatalogQuery[] }).queries;
}

function loaded(id: string): Catalogue {
  const { manifest, graph } = bundle(id);
  const db = newDb();
  prepareStore(db, manifest.schema, graph, manifest.types);
  return new Catalogue(new Engine(db, "memory"), catalogueOf(id));
}

describe.each(bundleIndex())("catalogue of bundle $id", ({ id }) => {
  it("types every query's parameters, under the names the bundle declares", () => {
    const declared = Object.fromEntries(catalogueOf(id).map((q) => [q.id, Object.keys(q.params).sort()]));
    const typed = Object.fromEntries(Object.entries(PARAMS).map(([q, p]) => [q, Object.keys(p).sort()]));
    expect(typed).toEqual(declared);
  });
});

describe("catalogue runs", () => {
  const catalogue = loaded("qa-doh-campus");

  it("returns rows by column name, their digest and the engine's time", async () => {
    const result = await catalogue.run("agent_campus_overview", { limit: 100 });
    expect(result.id).toBe("agent_campus_overview");
    expect(result.columns).toContain("building");
    expect(result.rows.length).toBeGreaterThan(0);
    expect(result.rows.every((row) => typeof row.building === "string")).toBe(true);
    expect(result.digest).toMatch(/^sha256:[0-9a-f]{64}$/);
    expect(result.ms).toBeGreaterThanOrEqual(0);
  });

  it("gives the same digest for the same rows, and another for other rows", async () => {
    const a = await catalogue.run("agent_campus_overview", { limit: 100 });
    const b = await catalogue.run("agent_campus_overview", { limit: 100 });
    const c = await catalogue.run("agent_campus_overview", { limit: 1 });
    expect(b.digest).toBe(a.digest);
    expect(c.digest).not.toBe(a.digest);
  });

  it("profiles a run on request: the plain run's rows and digest, with Relate's own counts beside them", async () => {
    const card = (await catalogue.run("agent_inbox", { building: null, limit: 1 })).rows[0]?.id;
    if (typeof card !== "string") throw new Error("the campus bundle has no card");
    const plain = await catalogue.run("web_today_path", { card });
    const profiled = await catalogue.run("web_today_path", { card }, true);
    expect(plain.profile).toBeUndefined();
    expect(profiled.digest).toBe(plain.digest);
    expect(profiled.rows).toEqual(plain.rows);
    expect(profiled.profile?.dbHits).toBeGreaterThan(0);
    expect(profiled.profile?.operators).toBeGreaterThan(1);
  });

  it("runs only queries the bundle's catalogue holds, by id", async () => {
    await expect(catalogue.run("MATCH (n) DETACH DELETE n", {})).rejects.toThrow(CatalogueError);
    await expect(catalogue.run("web_nothing", {})).rejects.toThrow(/not in this bundle's catalogue/);
  });

  it("refuses a missing, unknown or wrongly typed parameter before the engine sees it", async () => {
    await expect(catalogue.run("agent_campus_overview", {})).rejects.toThrow(/needs "limit"/);
    await expect(catalogue.run("agent_campus_overview", { limit: 5, building: "X" })).rejects.toThrow(/no parameter "building"/);
    await expect(catalogue.run("agent_campus_overview", { limit: "5" })).rejects.toThrow(/"limit" as int/);
    await expect(catalogue.run("agent_campus_overview", { limit: 2.5 })).rejects.toThrow(CatalogueError);
  });
});

describe("parameter check", () => {
  const faults = { id: "agent_faults", params: Object.fromEntries(Object.keys(PARAMS.agent_faults).map((k) => [k, ""])) };
  const valid = { building: null, limit: 10, rule: null, since: "2025-12-01", status: "open", until: null };

  it("takes null for a nullable parameter and a typed value for every other", () => {
    expect(() => checkParams(faults, valid)).not.toThrow();
    expect(() => checkParams(faults, { ...valid, limit: null })).toThrow(/"limit" as int/);
    expect(() => checkParams(faults, { ...valid, since: "1 Dec 2025" })).toThrow(/"since" as date or null/);
  });

  it("takes lists where the query takes a list", () => {
    const lookup = { id: "agent_entity_lookup", params: { ids: "" } };
    expect(() => checkParams(lookup, { ids: ["QA-DOH-ADM"] })).not.toThrow();
    expect(() => checkParams(lookup, { ids: "QA-DOH-ADM" })).toThrow(/"ids" as strings/);
  });

  it("refuses a query whose parameters in the bundle differ from the explorer's types", () => {
    expect(() => checkParams({ id: "agent_faults", params: { building: "" } }, valid)).toThrow(/does not expect/);
    expect(() => checkParams({ id: "web_unknown", params: {} }, {})).toThrow(/no parameter types/);
  });
});
