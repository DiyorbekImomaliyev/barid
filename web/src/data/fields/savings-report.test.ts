import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import { fitOf, REPORT_QUERY, wordsOf } from "@/data/fields/savings-report";

const catalog = (site: string): unknown => JSON.parse(readFileSync(fileURLToPath(new URL(`../../../public/data/${site}/catalog.json`, import.meta.url)), "utf8"));

describe("the measurement report's read", () => {
  it("takes the fit and the meter's own unit as mv_outcomes returns them, and leaves out what it does not", () => {
    const fit = fitOf({
      intervention: "I3",
      action: "Cover the pool.",
      applied_to: ["HTL-POOL"],
      unit: "kWh_th",
      meter_kind: "chilledwater",
      saved_kwh: 42145.4,
      ci_low: 34873.4,
      ci_high: 92798.3,
      confidence: 0.9,
      cv_rmse: 3.22,
      nmbe: 0.03,
      baseline_meets_g14: true,
      fsu_68: 0.0108,
      method: "TOWT (LBNL)",
      saved_tco2: 4.97,
      impact_assumptions:
        "Thermal saving (kWh_th) to plant electricity at 0.90 kW/TR, COP 3.9 (KAHRAMAA district cooling planning figure (DC workshop, 2014)); electricity to CO2 at 0.4606 kg/kWh (IEA (2025), Qatar); electricity to money at an illustrative 0.130 QAR/kWh (a price).",
    });
    expect(fit).toMatchObject({ unit: "kWh_th", saved: 42145.4, low: 34873.4, high: 92798.3, cvRmse: 3.22, meetsG14: true, fsu68: 0.0108 });
    expect(fit?.factors?.plantKwPerTr?.value).toBe(0.9);
    expect(fit?.factors?.grid.value).toBe(0.4606);
    expect(fitOf(undefined)).toBeNull();
    expect(fitOf({ intervention: "I9" })).toMatchObject({ saved: null, cvRmse: null, meetsG14: null, factors: null, appliedTo: [] });
  });

  it("names each column as the bundle's catalogue does, on both sites", () => {
    for (const site of ["qa-doh-campus", "qa-doh-hotel"]) {
      const words = wordsOf(catalog(site), REPORT_QUERY);
      expect(words.cv_rmse).toBe("Baseline CV(RMSE) percent, n - p");
      expect(words.baseline_meets_g14).toBe("Baseline within the Guideline 14 hourly limits");
      expect(words.fsu_68).toMatch(/^Fractional savings uncertainty at 68 %/);
    }
    expect(wordsOf({ queries: [] }, REPORT_QUERY)).toEqual({});
  });
});
