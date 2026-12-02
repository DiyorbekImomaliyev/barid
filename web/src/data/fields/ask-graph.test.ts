import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { Catalogue } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery } from "@/relate/types";
import { bundle, newDb } from "@/test/relate";

import {
  affectedOf,
  dayFor,
  kindLabel,
  kindWords,
  meterFor,
  metersOf,
  reachedOf,
  SEARCHED_DAYS,
  SIMILAR_DAYS,
  similarDaysOf,
  weekTo,
  type MeterDays,
} from "./ask-graph";

const json = (path: string): unknown => JSON.parse(readFileSync(fileURLToPath(new URL(`../../../public/data/${path}`, import.meta.url)), "utf8"));

function copyOf(site: string) {
  const { manifest, graph } = bundle(site);
  const db = newDb();
  prepareStore(db, manifest.schema, graph, manifest.types);
  const catalogue = new Catalogue(new Engine(db, "memory"), (json(`${site}/catalog.json`) as { queries: CatalogQuery[] }).queries);
  const kept = manifest.subset.day_profiles.days_per_meter;
  return { catalogue, meters: metersOf(json(`${site}/series.json`)), kept, ids: (label: string) => graph.nodes.filter((n) => n.labels.includes(label)).map((n) => n.id).sort() };
}

describe.each([
  ["qa-doh-campus", "LH-AHU-1", "LH-AHU-1-M-CHW"],
  ["qa-doh-hotel", "HTL-AHU-POOL", "HTL-AHU-POOL-M-CHW"],
])("on the %s copy, around %s", (site, unit, metered) => {
  const copy = copyOf(site);
  const week = weekTo("2026-10-31");
  const walk = copy.catalogue.run("agent_affected", { id: unit, ...week, limit: 200 });

  it("groups the walk by side and distance, nearest first, with counts and at most three names", async () => {
    const run = await walk;
    const rows = reachedOf(run);
    const affected = affectedOf(rows, Number(run.rows[0]?.reached));
    expect(affected.start?.id).toBe(unit);
    expect(affected.upstream.length).toBeGreaterThan(0);
    expect(affected.downstream.length).toBeGreaterThan(0);
    for (const rings of [affected.upstream, affected.downstream]) {
      expect(rings.map((r) => r.depth)).toEqual([...rings.map((r) => r.depth)].sort((a, b) => a - b));
      for (const ring of rings) {
        expect(ring.kinds.reduce((s, k) => s + k.count, 0)).toBe(ring.count);
        expect(ring.names.length).toBe(Math.min(3, ring.count));
      }
    }
    expect(affected.shown).toBe(rows.length);
    expect(affected.reached).toBeGreaterThanOrEqual(affected.shown);
  });

  it("finds the unit's own meter and days shaped like its latest running day", async () => {
    const rows = reachedOf(await walk);
    const meter = meterFor(rows, copy.meters);
    expect(meter?.id).toBe(metered);
    if (!meter) return;
    expect(copy.kept).toBe(30);
    const day = dayFor(meter, null, copy.kept);
    expect(day).toBe([...meter.days].reverse().find(([, kwh]) => kwh > 0)?.[0]);
    const from = `${meter.id}:${day ?? ""}`;
    const similar = await copy.catalogue.run("agent_similar_days", { day: from, k: SEARCHED_DAYS });
    // The search ranks every meter of the building; the panel keeps the meter searched from.
    expect(new Set(similar.rows.map((r) => (r.day as string).split(":")[0])).size).toBeGreaterThan(1);
    const shapes = await copy.catalogue.run("web_day_shapes", { days: similar.rows.map((r) => r.day as string) });
    const days = similarDaysOf(similar, shapes, from).slice(0, SIMILAR_DAYS);
    expect(days.length).toBeGreaterThanOrEqual(4);
    expect(days[0]).toMatchObject({ id: from, self: true, distance: 0 });
    expect(new Set(days.map((d) => d.date)).size).toBe(days.length);
    for (const d of days) {
      expect(d.shape?.length).toBe(24);
      expect(d.meter).toBe(meter.id);
      expect(d.meter + ":" + d.date).toBe(d.id);
      expect(d.building).toMatch(/^QA-DOH-/);
      expect(d.distance).toBeGreaterThanOrEqual(0);
    }
    expect(days.map((d) => d.distance)).toEqual([...days.map((d) => d.distance)].sort((a, b) => a - b));
  });
});

describe("choosing the day and the words", () => {
  const meter: MeterDays = {
    id: "X-M-CHW",
    kind: "chilledwater",
    targets: ["X"],
    days: [
      ["2026-10-28", 5],
      ["2026-10-29", 0],
      ["2026-10-30", 7],
      ["2026-10-31", 0],
    ],
  };

  it("prefers the finding's day when the copy holds it and the meter ran, else the latest day it ran", () => {
    expect(dayFor(meter, "2026-10-28", 30)).toBe("2026-10-28");
    expect(dayFor(meter, "2026-10-29", 30)).toBe("2026-10-30");
    expect(dayFor(meter, "2025-12-21", 30)).toBe("2026-10-30");
    expect(dayFor(meter, "2026-10-28", 2)).toBe("2026-10-30");
    expect(dayFor({ ...meter, days: [["2026-10-31", 0]] }, null, 30)).toBe("2026-10-31");
    expect(dayFor({ ...meter, days: [] }, null, 30)).toBeNull();
  });

  it("takes the meter named after a node, or the one meter that targets it, nearest first", () => {
    const meters: MeterDays[] = [
      { ...meter, id: "ETS-M-A", targets: ["ETS"] },
      { ...meter, id: "ETS-M-B", targets: ["ETS"] },
      { ...meter, id: "RISER-M-CHW", targets: ["ETS"] },
      { ...meter, id: "B-M-CHW", targets: ["B"] },
    ];
    const walk = [
      { id: "ROOM", direction: "start" as const, depth: 0 },
      { id: "B", direction: "downstream" as const, depth: 1 },
      { id: "ETS", direction: "upstream" as const, depth: 2 },
      { id: "RISER", direction: "upstream" as const, depth: 1 },
    ];
    expect(meterFor(walk, meters)?.id).toBe("RISER-M-CHW");
    expect(meterFor(walk.slice(0, 3), meters)?.id).toBe("B-M-CHW");
    expect(meterFor(walk.slice(0, 1), meters)).toBeNull();
  });

  it("counts kinds in plain words and windows a week to the last day", () => {
    expect(kindWords("AHU", 1)).toBe("1 air unit");
    expect(kindWords("Zone", 6)).toBe("6 room groups");
    expect(kindWords("VAV", 2)).toBe("2 air boxes");
    expect(kindLabel("equipment", "AHU")).toBe("Air unit");
    expect(kindLabel("room", "GuestRoom")).toBe("Guest room");
    expect(kindLabel("finding", "Fault")).toBe("Finding");
    expect(weekTo("2026-03-02")).toEqual({ since: "2026-02-24", until: "2026-03-02" });
  });
});
