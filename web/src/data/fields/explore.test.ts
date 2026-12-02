import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { beforeAll, describe, expect, it } from "vitest";

import type { Rule } from "@/data/types";
import { Catalogue } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery, Manifest } from "@/relate/types";
import { bundle, newDb } from "@/test/relate";

import { campusOf, endOf, EXPLORE_READ, faultsOf, metaOf, rulesOf } from "./explore";

const json = (path: string): unknown => JSON.parse(readFileSync(fileURLToPath(new URL(`../../../public/${path}`, import.meta.url)), "utf8"));

const SITE = "qa-doh-campus";

describe("Explore's fields from the campus bundle", () => {
  let catalogue: Catalogue;
  let manifest: Manifest;

  beforeAll(() => {
    const site = bundle(SITE);
    manifest = site.manifest;
    const db = newDb();
    prepareStore(db, manifest.schema, site.graph, manifest.types);
    catalogue = new Catalogue(new Engine(db, "memory"), (json(`data/${SITE}/catalog.json`) as { queries: CatalogQuery[] }).queries);
  });

  const read = async <K extends keyof typeof EXPLORE_READ>(field: K) => {
    const spec = EXPLORE_READ[field];
    return spec.shape(await catalogue.run(spec.query, spec.params), manifest) as ReturnType<(typeof EXPLORE_READ)[K]["shape"]>;
  };

  it("stands on the store's last day of data, at its last hour, and names the store and the build", async () => {
    const meta = await read("meta");
    expect(meta.as_of).toBe("2026-10-31T23:00:00+03:00");
    expect(meta.store).toBe("qa-doh-campus.rl");
    expect(meta.build).toEqual({ ...manifest.versions, digest: manifest.digest });
    expect(() => metaOf({ rows: [] }, manifest)).toThrow(/last day/);
    expect(() => metaOf({ rows: [{ last_day: "2026-10-31" }] }, {})).toThrow(/manifest/);
  });

  it("draws the whole campus: every building, floor, zone, room, unit, schedule, event and class", async () => {
    const campus = await read("campus");
    for (const key of ["buildings", "floors", "zones", "rooms", "ahus", "follows", "schedules", "ets", "events", "meetings"] as const) {
      expect(campus[key].length, key).toBeGreaterThan(0);
    }
    expect(campus.site).toBeTruthy();
    expect(campus.plant).toBeTruthy();
    expect(campus.bundle.id).toBe(SITE);
    expect(campus.zones.map((z) => z.id)).toEqual(campus.zones.map((z) => z.id).sort());
  });

  it("lists each fault once, with its unit and symptom zones in id order, and the ones still running when the data ends", async () => {
    const faults = await read("faults");
    expect(new Set(faults.map((f) => f.id)).size).toBe(faults.length);
    for (const f of faults) expect(f.zones, f.id).toEqual([...f.zones].sort());
    const running = faults.filter((f) => !f.resolved_at).map((f) => f.id);
    for (const id of [
      "ets_low_delta_t:ETS-LIB:20260614T0700",
      "ahu_sat_high_cooling_saturated:LIB-AHU-1:20260719T0900",
      "zone_too_cold:ENG-L1-Z2:20260906T1600",
      "zone_overcooled_unscheduled:ENG-L1-Z2:20260906T1800",
      "ahu_cooling_on_weekend:ADM-AHU-1:20261003T0700",
    ])
      expect(running, id).toContain(id);
  });

  it("lists the detection rules once each, with the safety floor marked", async () => {
    const rules = await read("rules");
    expect(new Set(rules.map((rule) => rule.id)).size).toBe(rules.length);
    expect(rules.map((rule) => rule.id)).toContain("ets_energy_balance");
    expect(rules.filter((rule) => (rule as Rule & { safety_floor?: boolean }).safety_floor).map((rule) => rule.id)).toEqual(["zone_too_cold"]);
  });

  it("ends a resolved fault with the hour after the last it was seen, and leaves a running one without an end", () => {
    expect(endOf({ status: "resolved", last_seen: "2026-10-29T20:00+03:00[Asia/Qatar]" })).toBe("2026-10-29T18:00:00.000Z");
    expect(endOf({ status: "open", last_seen: "2026-10-31T16:00+03:00[Asia/Qatar]" })).toBeNull();
    expect(endOf({ status: "resolved", resolved_at: "2025-12-23T09:00+03:00", last_seen: "2025-12-22T10:00+03:00" })).toBe("2025-12-23T09:00+03:00");
    expect(() => endOf({ id: "F", status: "resolved" })).toThrow(/last hour seen/);
  });

  it("refuses rows that do not make the field", () => {
    expect(() => campusOf({ rows: [{ part: "building", props: {}, links: {} }] })).toThrow(/bundle, site or plant/);
    expect(() => campusOf({ rows: [{ part: "tower", props: {}, links: {} }] })).toThrow(/unknown part/);
    expect(() => faultsOf({ rows: [{ props: {}, equipment: "X", equipment_kind: "AHU", zones: null }] })).toThrow(/zones/);
    expect(() => rulesOf({ rows: [{ props: null }] })).toThrow(/not a map/);
  });
});
