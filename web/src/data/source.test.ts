import { describe, expect, it } from "vitest";

import { fixtureFetch } from "@/test/fixtures";

import { composeSource, once, type FieldReader } from "./fields/compose";
import { ALL_FIXTURES, DATASET_FIELDS, type FieldRegistry } from "./fields/registry";
import { DataError, type DataSource, type Dataset } from "./source";
import { fixtureSource } from "./source-fixture";
import { forcedStateOf, forceState, healthOf, withoutFindings } from "./states";

const online = () => true;

async function fixtures(): Promise<Dataset> {
  return fixtureSource({ fetch: fixtureFetch().fetch, online }).load();
}

describe("fixture source", () => {
  it("serves every Dataset field, each file fetched once", async () => {
    const { fetch, requests } = fixtureFetch();
    const data = await fixtureSource({ fetch, online }).load();
    expect(Object.keys(data).sort()).toEqual([...DATASET_FIELDS].sort());
    expect(requests.filter((f) => f === "faults.json")).toHaveLength(1);
    expect(requests.every((f) => f.endsWith(".json"))).toBe(true);
    expect(data.meta.as_of).toMatch(/^2025-12-31T08:00/);
    expect(data.faults.length).toBeGreaterThan(0);
    expect(data.rules.length).toBeGreaterThan(0);
    expect(data.hotel.rooms.length).toBe(data.hotel.floors.length * 20);
    expect(Object.keys(data.annotations.notes).length).toBeGreaterThan(0);
  });

  it("says the data is unreachable when a request fails online, and offline when the browser is", async () => {
    const down = fixtureFetch(() => Promise.reject(new TypeError("Failed to fetch")));
    await expect(fixtureSource({ fetch: down.fetch, online }).load()).rejects.toMatchObject({ kind: "unreachable" });
    await expect(fixtureSource({ fetch: down.fetch, online: () => false }).load()).rejects.toMatchObject({ kind: "offline" });
  });

  it("names the file on an HTTP error and on bad JSON", async () => {
    const missing = fixtureFetch((file) => new Response("", { status: file === "daily.json" ? 404 : 200 }));
    await expect(fixtureSource({ fetch: missing.fetch, online }).load()).rejects.toThrow(DataError);
    const garbled = fixtureFetch(() => new Response("{"));
    await expect(fixtureSource({ fetch: garbled.fetch, online }).load()).rejects.toMatchObject({ kind: "invalid" });
  });

  it("fetches again on the next load after a failure", async () => {
    let fail = true;
    const flaky = fixtureFetch((file) => (fail ? Promise.reject(new TypeError("offline")) : fixtureFetch().fetch(file)));
    const source = once(fixtureSource({ fetch: flaky.fetch, online }));
    await expect(source.load()).rejects.toThrow(DataError);
    fail = false;
    const data = await source.load();
    expect(data.campus.buildings.length).toBeGreaterThan(0);
    expect(await source.load()).toBe(data);
  });
});

describe("composeSource", () => {
  const reader =
    (tag: string): FieldReader =>
    (field) =>
      Promise.resolve(`${tag}:${field}` as never);

  it("reads each field from the reader its registry entry names", async () => {
    const registry: FieldRegistry = { ...ALL_FIXTURES, meta: { origin: "relate", query: "web_meta", label: "the as-of time" } };
    const data = (await composeSource({ fixture: reader("fixture"), relate: reader("relate") }, registry).load()) as unknown as Record<string, string>;
    expect(data.meta).toBe("relate:meta");
    expect(data.campus).toBe("fixture:campus");
  });

  it("fails the load when an origin has no reader", async () => {
    const registry: FieldRegistry = { ...ALL_FIXTURES, series: { origin: "relate", query: "web_series", label: "hourly readings" } };
    await expect(composeSource({ fixture: reader("fixture") }, registry).load()).rejects.toThrow(/"series"/);
  });
});

describe("forced states", () => {
  const source: DataSource = { load: fixtures };

  it("reads only the five known states from the URL", () => {
    expect(forcedStateOf(new URLSearchParams("state=stale"))).toBe("stale");
    expect(forcedStateOf(new URLSearchParams("state=down"))).toBeNull();
    expect(forcedStateOf(new URLSearchParams(""))).toBeNull();
  });

  it("holds loading open and fails error with nothing saved", async () => {
    const settled = await Promise.race([forceState(source, "loading").load().then(() => "settled"), new Promise((r) => setTimeout(() => r("open"), 50))]);
    expect(settled).toBe("open");
    await expect(forceState(source, "error").load()).rejects.toMatchObject({ kind: "unreachable", message: expect.stringContaining("5 s") as unknown });
  });

  it("empties the findings and faults and keeps the building", async () => {
    const data = await forceState(source, "empty").load();
    expect(data.judgments).toEqual([]);
    expect(data.faults).toEqual([]);
    expect(data.campus.buildings.length).toBeGreaterThan(0);
    expect(withoutFindings(data)).toEqual(data);
  });

  it("keeps the data when stale or offline and says so through the health", () => {
    expect(forceState(source, "stale")).toBe(source);
    expect(forceState(source, "offline")).toBe(source);
    expect(healthOf("stale", true)).toBe("stale");
    expect(healthOf("offline", true)).toBe("offline");
    expect(healthOf(null, false)).toBe("offline");
    expect(healthOf(null, true)).toBe("fresh");
    expect(healthOf("empty", true)).toBe("fresh");
  });
});
