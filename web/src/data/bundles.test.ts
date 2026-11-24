import { describe, expect, it } from "vitest";

import { countGraph, Engine, prepareStore } from "@/relate/engine";
import { bundle, bundleIndex, newDb } from "@/test/relate";

import { VERDICTS } from "@/lib/outcome";

import { Q } from "./queries";

/** Every published bundle loads under its graph type and answers every explorer query. */
describe.each(bundleIndex())("bundle $id", (entry) => {
  const { manifest, graph } = bundle(entry.id);
  const db = newDb();
  prepareStore(db, manifest.schema, graph, manifest.types);
  const engine = new Engine(db, "memory");

  it("loads completely", () => {
    expect(countGraph(db)).toEqual({ nodes: manifest.counts.nodes, relationships: manifest.counts.relationships });
    expect(manifest.subset.core.exported).toBeLessThanOrEqual(manifest.subset.core.budget);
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

  it("gives every outcome what the Savings view shows (barid.mv OUTCOME_CONTRACT)", () => {
    for (const o of engine.query(Q.outcomes.statement, Q.outcomes.defaults).rows) {
      expect(Object.keys(VERDICTS)).toContain(o.verdict);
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
