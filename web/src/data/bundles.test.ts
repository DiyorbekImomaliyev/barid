import { describe, expect, it } from "vitest";

import { countGraph, Engine, prepareStore } from "@/relate/engine";
import { bundle, bundleIndex, bundleSeries, newDb } from "@/test/relate";

/** Where each building sits and how large it is: the site plan the exporter places. */
const SITE_PLAN = `
MATCH (b:Building)
WITH b, coalesce(b.loc, b.location) AS at
RETURN b.id AS id, b.floor_area_m2 AS area, at.longitude AS lon, at.latitude AS lat
ORDER BY id LIMIT 500`;

/** Each measured outcome with the fields the Savings view shows (barid.mv OUTCOME_CONTRACT). */
const OUTCOMES = `
MATCH (:Intervention)-[:VERIFIED_BY]->(o:Outcome)
RETURN o.verdict AS verdict, o.verdict_reason AS verdict_reason, o.simulated AS simulated, o.unit AS unit,
       o.saved_kwh AS saved_kwh, o.ci_low AS ci_low, o.ci_high AS ci_high, o.plant_kw_per_tr AS plant_kw_per_tr,
       o.saved_kwh_elec AS saved_kwh_elec, o.grid_kgco2_per_kwh AS grid_kgco2_per_kwh, o.saved_tco2 AS saved_tco2,
       o.tariff_qar_per_kwh AS tariff_qar_per_kwh, round(o.saved_kwh_elec * o.tariff_qar_per_kwh) AS saved_qar,
       o.impact_assumptions AS impact_assumptions, o.method AS method, o.cv_rmse AS cv_rmse, o.nmbe AS nmbe, o.r2 AS r2
LIMIT 50`;

/** The verdicts an Outcome can hold (`barid.mv.outcome.Verdict`, named in `OUTCOME_CONTRACT`). */
const VERDICTS = ["verified", "verified_not_g14_compliant", "inconclusive", "increased"];

/** Every published bundle loads under its graph type, places its buildings and carries what Savings shows. */
describe.each(bundleIndex())("bundle $id", (entry) => {
  const { manifest, graph } = bundle(entry.id);
  const db = newDb();
  prepareStore(db, manifest.schema, graph, manifest.types);
  const engine = new Engine(db, "memory");

  it("loads completely", () => {
    expect(countGraph(db)).toEqual({ nodes: manifest.counts.nodes, relationships: manifest.counts.relationships });
    expect(manifest.subset.core.exported).toBeLessThanOrEqual(manifest.subset.core.budget);
    expect(manifest.subset.search_entries.exported).toBe(manifest.subset.search_entries.total);
  });

  it("places every building on the site plan", () => {
    const plan = engine.query(SITE_PLAN, {}).rows;
    expect(plan.length).toBe(manifest.counts.labels.Building ?? 0);
    for (const row of plan) {
      expect(typeof row.lon).toBe("number");
      expect(typeof row.lat).toBe("number");
    }
  });

  it("states a building's annual energy per m² only for a whole year of its meters", () => {
    const areas = new Map(engine.query(SITE_PLAN, {}).rows.map((r) => [r.id, r.area]));
    const day = 86_400_000;
    for (const year of bundleSeries(entry.id, manifest).annual ?? []) {
      expect((Date.parse(year.end) - Date.parse(year.start)) / day + 1, year.kind).toBe(year.days);
      expect(["kWh", "kWh_th"]).toContain(year.unit);
      for (const b of year.buildings) {
        expect(areas.get(b.id) ?? null, b.id).toBe(b.floor_area_m2);
        expect(b.days).toBeLessThanOrEqual(year.days);
        if (b.kwh_per_m2 == null) {
          expect(b.days < year.days || !b.floor_area_m2, b.id).toBe(true);
        } else {
          expect(b.days, b.id).toBe(year.days);
          expect(b.kwh_per_m2).toBeCloseTo(b.kwh / (b.floor_area_m2 ?? Number.NaN), 1);
        }
      }
    }
  });

  it("carries the attribution every cited dataset requires", () => {
    const { attributions = [], sources = [] } = manifest.provenance;
    for (const source of sources) {
      expect(attributions).toEqual(expect.arrayContaining(source.attributions ?? []));
    }
    // ERA5 through Open-Meteo: both licences ask for these two lines.
    if (sources.some((s) => s.id === "D005")) {
      expect(attributions).toEqual(
        expect.arrayContaining(["Weather data by Open-Meteo.com", "Contains modified Copernicus Climate Change Service information"]),
      );
    }
  });

  it("gives every outcome what the Savings view shows (barid.mv OUTCOME_CONTRACT)", () => {
    for (const o of engine.query(OUTCOMES, {}).rows) {
      expect(VERDICTS).toContain(o.verdict);
      expect(typeof o.verdict_reason).toBe("string");
      expect(["kWh", "kWh_th"]).toContain(o.unit);
      for (const key of ["saved_kwh", "ci_low", "ci_high", "saved_kwh_elec", "grid_kgco2_per_kwh", "saved_tco2", "tariff_qar_per_kwh", "saved_qar", "cv_rmse", "nmbe"]) {
        expect(typeof o[key], key).toBe("number");
      }
      // Thermal energy is never priced or turned into CO2 directly: it goes through the plant.
      expect(o.unit === "kWh_th" ? typeof o.plant_kw_per_tr : "number").toBe("number");
      expect(typeof o.impact_assumptions).toBe("string");
      expect(o.simulated).toBe(manifest.simulated);
    }
  });

  it("is listed as what it is, with its licence", () => {
    expect([entry.simulated, entry.sample, entry.digest]).toEqual([manifest.simulated, manifest.sample, manifest.digest]);
    expect(manifest.provenance.licence).not.toBe("unspecified");
  });
});
