import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { beforeAll, describe, expect, it } from "vitest";

import type { Campus, Fault, Rule } from "@/data/types";
import { Catalogue } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery, Manifest } from "@/relate/types";
import { bundle, newDb } from "@/test/relate";

import { campusOf, endOf, EXPLORE_READ, faultsOf, metaOf, rulesOf } from "./explore";

const json = (path: string): unknown => JSON.parse(readFileSync(fileURLToPath(new URL(`../../../public/${path}`, import.meta.url)), "utf8"));

/** Drops the keys the store keeps that no screen reads (a fault's note, a rule's thresholds). */
const without = (key: string) => (item: object) => Object.fromEntries(Object.entries(item).filter(([k]) => k !== key));

const SITE = "qa-doh-campus";

/**
 * One spelling for what both sides mean alike: the engine writes a temporal with its seconds ("07:00:00+03:00"), the
 * sample fixture without ("07:00+03:00"); and the fixture kept a site's or building's spatial location as text,
 * which the query leaves out (lat and lon carry it).
 */
function same(value: unknown): unknown {
  if (typeof value === "string") return value.replace(/T(\d{2}:\d{2}):00([+-]\d{2}:\d{2})/, "T$1$2");
  if (Array.isArray(value)) return value.map(same);
  if (value && typeof value === "object") {
    const entries = Object.entries(value).filter(([k]) => k !== "location");
    return Object.fromEntries(entries.sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => [k, same(v)]));
  }
  return value;
}

/** Lists compared as sets: the store's order is its own (by id), the sample fixture's was not. */
const asSet = (items: readonly unknown[]) => new Set(items.map((x) => JSON.stringify(same(x))));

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

  it("draws the campus the fixture describes: every building, floor, zone, room, unit, schedule, event and class", async () => {
    const campus = await read("campus");
    const sample = json("fixtures/campus.json") as Campus;
    for (const key of ["buildings", "floors", "zones", "rooms", "ahus", "follows", "schedules", "ets", "events", "meetings"] as const) {
      expect(asSet(campus[key]), key).toEqual(asSet(sample[key]));
    }
    expect(same(campus.site)).toEqual(same(sample.site));
    expect(same(campus.plant)).toEqual(same(sample.plant));
    expect(campus.bundle.id).toBe(SITE);
    expect(campus.zones.map((z) => z.id)).toEqual(campus.zones.map((z) => z.id).sort());
  });

  it("lists every fault the fixture lists, oldest first, with its unit and symptom zones", async () => {
    const faults = await read("faults");
    const sample = (json("fixtures/faults.json") as { faults: Fault[] }).faults;
    // The store lists a fault's zones in id order.
    const sorted = sample.map((f) => ({ ...f, zones: [...f.zones].sort() }));
    const inSample = new Set(sample.map((f) => f.id));
    // A zone's case now also carries the cooling of its unscheduled hours, which the sample predates.
    const cooling = ["unscheduled_cooling_kwh", "unscheduled_cooling_hours", "unscheduled_cooling_meter", "unscheduled_cooling_share"];
    const older = (f: object) => Object.fromEntries(Object.entries(f).filter(([k]) => k !== "note" && !cooling.includes(k)));
    expect(same(faults.filter((f) => inSample.has(f.id)).map(older))).toEqual(same(sorted));
    // The faults planted in 2026 and still running when the data ends.
    expect(faults.filter((f) => !inSample.has(f.id)).map((f) => f.id)).toEqual([
      "ets_low_delta_t:ETS-LIB:20260614T0700",
      "ahu_sat_high_cooling_saturated:LIB-AHU-1:20260719T0900",
      "zone_too_cold:ENG-L1-Z2:20260906T1600",
      "zone_overcooled_unscheduled:ENG-L1-Z2:20260906T1800",
      "ahu_cooling_on_weekend:ADM-AHU-1:20261003T0700",
    ]);
  });

  it("lists the detection rules the fixture lists, and the rules the store has gained since", async () => {
    const rules = await read("rules");
    const sample = (json("fixtures/faults.json") as { rules: Rule[] }).rules;
    const inSample = new Set(sample.map((rule) => rule.id));
    const shared = rules.filter((rule) => inSample.has(rule.id));
    expect(shared.map(without("thresholds")).map(without("safety_floor")).map(without("phrase"))).toEqual(sample);
    expect(rules.filter((rule) => !inSample.has(rule.id)).map((rule) => rule.id)).toEqual(["ets_energy_balance"]);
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
