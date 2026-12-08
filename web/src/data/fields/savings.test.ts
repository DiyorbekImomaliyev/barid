import { describe, expect, it } from "vitest";

import { coverageOf, fixesOf, meterWords, seriesOf, waitingOf, wholeNote } from "@/data/fields/savings";

const outcome = {
  saved_kwh_elec: 42048.6,
  ci_low_cal_elec: 41470.8,
  ci_high_cal_elec: 44813.4,
  saved_pct: 29.1,
  verdict: "verified",
  verdict_reason: "Excludes zero.",
  window: "break 07:00-15:00, term 06:00-20:30",
  reporting_start: "2025-01-12",
  reporting_end: "2025-12-31",
  simulated: true,
  saved_qar: 5466,
  tariff_qar_per_kwh: 0.13,
  ci_low_real: 11158.1,
  ci_high_real: 82108,
  real_includes_zero: false,
};

const row = {
  intervention: "I1",
  title: "A fix",
  outcome,
  meter: { id: "A-M", kind: "chilledwater", target: "First-floor classrooms", target_kind: "AHU" },
  whole_building: {
    id: "B-M",
    target: "Lecture Hall",
    target_kind: "Building",
    saved_kwh: 40908.6,
    saved_pct: 13.4,
    ci_low_cal: 39306,
    ci_high_cal: 47263.6,
    verdict: "verified",
    verdict_reason: "Excludes zero.",
    ci_low_real: -24568.1,
    ci_high_real: 125820,
    real_includes_zero: true,
  },
  plan: {
    version: 1,
    digest: "ab0525ac531484c9",
    frozen_at: "2025-01-12T00:00:00+03:00",
    window: "break 07:00-15:00, term 06:00-20:30",
    model: "lowest CV(RMSE)",
    features: ["outdoor temperature"],
    interval_method: "placebo_conformal",
    calibration: "air_unit placebo units",
    json: JSON.stringify({ baseline: ["2024-01-12", "2025-01-11"], reporting: ["2025-01-12", "2025-12-31"], role: "air_unit" }),
  },
};

describe("fixesOf", () => {
  it("takes the figures as the store wrote them, in electricity", () => {
    const [fix] = fixesOf({ rows: [row] });
    expect(fix).toMatchObject({ id: "I1", kwh: 42048.6, low: 41470.8, high: 44813.4, pct: 29.1, verdict: "verified", simulated: true });
    expect(fix?.meter).toEqual({ id: "A-M", words: "First-floor classrooms air unit" });
    expect(fix?.realIncludesZero).toBe(false);
  });

  it("carries the whole-building result and its own real-meter flag", () => {
    const whole = fixesOf({ rows: [row] })[0]?.whole;
    expect(whole).toMatchObject({ kwh: 40908.6, low: 39306, high: 47263.6, realIncludesZero: true, realLow: -24568.1 });
    expect(whole?.meter.words).toBe("Lecture Hall (whole building)");
  });

  it("keeps a building meter with no calibrated range, and its recorded units", () => {
    const bare = { ...row, outcome: { ...outcome, n_calibration: 63, calibration_coverage_pct: 93.7 }, whole_building: { ...row.whole_building, ci_low_cal: null, ci_high_cal: null } };
    const [fix] = fixesOf({ rows: [bare] });
    expect(fix?.whole).toMatchObject({ kwh: 40908.6, low: null, high: null });
    expect(fix?.calibrationUnits).toBe(63);
  });

  it("has no whole-building line when the fix is measured at the building already", () => {
    const empty = { ...row, whole_building: { id: null, saved_kwh: null, ci_low_cal: null, ci_high_cal: null } };
    expect(fixesOf({ rows: [empty] })[0]?.whole).toBeNull();
  });

  it("reads the plan's periods from its JSON and the frozen version and digest from the work order", () => {
    const { plan } = fixesOf({ rows: [row] })[0] ?? { plan: null };
    expect(plan).toMatchObject({ version: 1, digest: "ab0525ac531484c9", baseline: ["2024-01-12", "2025-01-11"], reporting: ["2025-01-12", "2025-12-31"], role: "air_unit" });
    expect(plan?.frozenAt?.toISOString()).toBe("2025-01-11T21:00:00.000Z");
  });

  it("refuses an outcome with no saving rather than showing zero", () => {
    expect(() => fixesOf({ rows: [{ ...row, outcome: { ...outcome, saved_kwh_elec: null } }] })).toThrow(/no saving/);
  });
});

describe("meterWords", () => {
  it("names the meter by what it meters, and falls back to its id", () => {
    expect(meterWords("X", "Lecture Hall", "Building")).toBe("Lecture Hall (whole building)");
    expect(meterWords("X", "First-floor classrooms", "AHU")).toBe("First-floor classrooms air unit");
    expect(meterWords("X", "Pool hall dehumidification unit", "AHU")).toBe("Pool hall dehumidification unit");
    expect(meterWords("X", null, null)).toBe("X");
  });
});

describe("waitingOf", () => {
  it("shows what will be measured only once a plan is frozen", () => {
    const base = { intervention: "INT-1", title: "Zone cooled", applied_to: ["LH-AHU-2"] };
    const [open, frozen] = waitingOf({
      rows: [
        { ...base, plan: { version: null, window: null, model: null, meter: null } },
        { ...base, plan: { version: 1, window: "break 07:00-15:00", model: "TOWT", meter: "LH-M-CHW" } },
      ],
    });
    expect(open?.plan).toBeNull();
    // A plan with no start given reads its start as unknown.
    expect(frozen?.plan).toEqual({ version: 1, window: "break 07:00-15:00", model: "TOWT", meter: "LH-M-CHW", start: null });
  });
});

describe("seriesOf", () => {
  const file = { format: "barid-savings/1", fixes: { I1: { meter: "A-M", window: "w", reporting: ["2025-01-12", "2025-12-31"], days: [["2025-01-12", 10, 5]], calendar: [["2025-03-02", "2025-03-06", "ramadan"]] } } };
  it("reads each fix's days and shaded stretches", () => {
    const s = seriesOf(file).get("I1");
    expect(s?.days).toEqual([{ day: "2025-01-12", baseline: 10, actual: 5 }]);
    expect(s?.shades).toEqual([{ from: "2025-03-02", to: "2025-03-06", kind: "ramadan" }]);
  });
  it("refuses another format", () => {
    expect(() => seriesOf({ ...file, format: "barid-savings/2" })).toThrow(/not barid-savings\/1/);
  });
});

describe("coverageOf", () => {
  const unit = (covered: number, units: number, pct: number) => ({ covered, units, coverage_pct: pct, binomial_95_pct: [0, 1], within_target: true });
  const proofs = {
    format: "barid-proofs/1",
    savings_interval: {
      title: "t",
      level_pct: 90,
      target: { coverage_pct: 90 },
      coverage: { pooled: unit(175, 213, 82.16) },
      sensitivity: { all_units: { calibration_units: 93, q_lo_pct: -27.8, q_hi_pct: 21.4 } },
    },
    placebo_interval: {
      windows: [{ window: "w", plans: ["I1"], coverage: { air_unit: unit(58, 63, 92.06), building: unit(34, 36, 94.44), pooled: unit(92, 99, 92.93) } }],
    },
  };
  it("takes the plan's own no-fix units by its role, and the real meters pooled", () => {
    const c = coverageOf(proofs, "I1", "air_unit");
    expect(c.placebo).toEqual({ covered: 58, units: 63, pct: 92.06 });
    expect(c.real).toEqual({ covered: 175, units: 213, pct: 82.16 });
    // The real-meter range is calibrated on the meters whose baseline meets Guideline 14, not on all 213.
    expect(c.realRangeUnits).toBe(93);
    expect(c.targetPct).toBe(90);
  });
  it("has no placebo figure for a fix no window names", () => {
    expect(coverageOf(proofs, "I9", null).placebo).toBeNull();
  });
  it("prefers the units the Outcome recorded for its own twin over the window, which pools both twins", () => {
    const c = coverageOf(proofs, "I1", "air_unit", { units: 63, pct: 93.65 });
    expect(c.placebo).toEqual({ covered: 59, units: 63, pct: 93.65 });
  });
});

describe("wholeNote", () => {
  it("says how much less the building reads, and whether the unit's figure is inside its range", () => {
    expect(wholeNote({ kwh: 42048.6 }, { kwh: 40908.6, low: 39306, high: 47263.6 })).toBe(
      "The building meter reads 1,140 kWh less: each meter has its own baseline, and the building's also carries the rest of the building. The unit's figure is inside the building's range.",
    );
    expect(wholeNote({ kwh: 100 }, { kwh: 150, low: null, high: null })).toMatch(/^The building meter reads 50 kWh more: .*building\.$/);
  });
  it("says when the building reads the other way", () => {
    expect(wholeNote({ kwh: 10786 }, { kwh: -26494, low: null, high: null })).toMatch(/^The building meter reads the other way/);
  });
});
