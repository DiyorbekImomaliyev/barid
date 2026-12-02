import { describe, expect, it } from "vitest";

import { composeSource, once, type FieldReader } from "./fields/compose";
import { FIELDS, type FieldRegistry } from "./fields/registry";
import { DataError, type DataSource, type Dataset } from "./source";
import { forcedStateOf, forceState, healthOf, withoutFindings } from "./states";

/** A dataset with one fault and one building: enough to see what each forced state keeps and drops. */
const dataset = { meta: { as_of: "2026-10-31T23:00:00+03:00" }, campus: { buildings: [{ id: "B" }] }, faults: [{ id: "F" }] } as unknown as Dataset;

describe("once", () => {
  it("loads once and shares the result, and tries again after a failure", async () => {
    let fail = true;
    let loads = 0;
    const source = once({
      load: () => {
        loads += 1;
        return fail ? Promise.reject(new DataError("unreachable", "down")) : Promise.resolve(dataset);
      },
    });
    await expect(source.load()).rejects.toThrow(DataError);
    fail = false;
    expect(await source.load()).toBe(dataset);
    expect(await source.load()).toBe(dataset);
    expect(loads).toBe(2);
  });
});

describe("composeSource", () => {
  const reader =
    (tag: string): FieldReader =>
    (field) =>
      Promise.resolve(`${tag}:${field}` as never);

  it("reads each field from the reader its registry entry names", async () => {
    const data = (await composeSource({ relate: reader("relate"), bundle: reader("bundle") }, FIELDS).load()) as unknown as Record<string, string>;
    expect(data.meta).toBe("relate:meta");
    expect(data.series).toBe("bundle:series");
  });

  it("fails the load when an origin has no reader", async () => {
    const registry: FieldRegistry = { ...FIELDS, series: { origin: "relate", query: "web_series", label: "hourly readings" } };
    await expect(composeSource({ bundle: reader("bundle") }, registry).load()).rejects.toThrow(/"meta"|"series"/);
  });
});

describe("forced states", () => {
  const source: DataSource = { load: () => Promise.resolve(dataset) };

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

  it("empties the faults and keeps the building", async () => {
    const data = await forceState(source, "empty").load();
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
