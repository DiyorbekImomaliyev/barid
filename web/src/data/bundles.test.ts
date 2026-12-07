import { describe, expect, it } from "vitest";

import { countGraph, Engine, prepareStore } from "@/relate/engine";
import { bundle, bundleIndex, bundleSeries, newDb } from "@/test/relate";

import { Q } from "./queries";

/** The verdicts an Outcome can hold (`barid.mv.outcome.Verdict`, named in `OUTCOME_CONTRACT`). */
const VERDICTS = ["verified", "verified_not_g14_compliant", "inconclusive", "increased"];

/** Every published bundle loads under its graph type and answers every explorer query. */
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

  it.each(Object.entries(Q))("runs %s", (_, query) => {
    expect(() => engine.query(query.statement, query.defaults)).not.toThrow();
  });

  it("places every building on the site plan", () => {
    const plan = engine.query(Q.sitePlan.statement, Q.sitePlan.defaults).rows;
    expect(plan.length).toBe(manifest.counts.labels.Building ?? 0);
    for (const row of plan) {
      expect(typeof row.lon).toBe("number");
      expect(typeof row.lat).toBe("number");
    }
  });

  it("states a building's annual energy per m² only for a whole year of its meters", () => {
    const areas = new Map(engine.query(Q.sitePlan.statement, Q.sitePlan.defaults).rows.map((r) => [r.id, r.area]));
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
    for (const o of engine.query(Q.outcomes.statement, Q.outcomes.defaults).rows) {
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
