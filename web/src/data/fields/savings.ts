import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";

import { readCopy, useYourCopy } from "@/data/commands";
import { bundleFile, SITE } from "@/data/fields/bundle";
import { SCREEN_READS } from "@/data/fields/registry";
import { proofsOf, type Proofs, type Read } from "@/data/fields/today";
import { DataError, unreachableText } from "@/data/source";
import { HOTEL_SITE } from "@/data/hotel";
import { useSite } from "@/data/prefs";
import { forcedStateOf } from "@/data/states";
import { int } from "@/lib/format";
import type { QueryId } from "@/relate/catalogue";
import type { Row, RunResult } from "@/relate/types";

/**
 * Savings, read from the visitor's own copy of the graph and from the bundle, never from a fixture:
 *
 * - each measured fix, its figures, its whole-building twin and its frozen plan: `web_savings_outcomes`;
 * - the approved fixes not yet measured: `web_savings_waiting`;
 * - each fix's daily baseline and meter: the bundle's `savings.json`; the interval's coverage: `proofs.json`.
 *
 * The rows are shaped here; the view only draws. Every energy figure is kWh of electricity.
 */

const LIMIT = 50;
/** The two catalogue reads, run on the visitor's copy. */
export const READS = { outcomes: "web_savings_outcomes", waiting: "web_savings_waiting" } as const satisfies Record<string, QueryId>;
export const SAVINGS_FORMAT = "barid-savings/1";

type Obj = Record<string, unknown>;

function obj(value: unknown, what: string): Obj {
  if (value === null || typeof value !== "object" || Array.isArray(value)) throw new Error(`${what} is not a map`);
  return value as Obj;
}

const id = (row: Row): string => (typeof row.intervention === "string" ? row.intervention : "");
const text = (v: unknown): string | null => (typeof v === "string" && v !== "" ? v : null);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const strings = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);

function need(v: number | null, what: string): number {
  if (v === null) throw new Error(`the outcome has no ${what}`);
  return v;
}

// --- The plan, frozen at approval ----------------------------------------------------------------------------------

export interface Plan {
  version: number | null;
  digest: string | null;
  frozenAt: Date | null;
  /** The day types and hours the fix acts in, as the plan words them. */
  window: string | null;
  model: string | null;
  features: string[];
  intervalMethod: string | null;
  calibration: string | null;
  baseline: [string, string] | null;
  reporting: [string, string] | null;
  /** Whose no-fix units calibrated the range: "air_unit" or "building". */
  role: string | null;
  /** The IPMVP option the plan measures by: "B" (the unit's own meter) or "C" (the whole building's). */
  option: string | null;
  /** The weather streams the baseline is adjusted with. */
  temperature: string | null;
  humidity: string | null;
  /** The baselines the plan chooses among, in its order. */
  candidates: string[];
  /** The smallest saving the baseline year can tell from noise, in the meter's unit. */
  mdsKwh: number | null;
  /** The interval's confidence level, 0 to 1. */
  confidence: number | null;
}

function span(v: unknown): [string, string] | null {
  return Array.isArray(v) && typeof v[0] === "string" && typeof v[1] === "string" ? [v[0], v[1]] : null;
}

function planOf(value: unknown): Plan {
  const p = obj(value, "a plan");
  let body: Obj = {};
  const json = text(p.json);
  if (json) {
    try {
      body = obj(JSON.parse(json), "the plan");
    } catch {
      body = {};
    }
  }
  const at = text(p.frozen_at);
  const frozen = at ? new Date(at.replace(/\[[^\]]*\]$/, "")) : null;
  return {
    version: num(p.version),
    digest: text(p.digest),
    frozenAt: frozen && !Number.isNaN(frozen.getTime()) ? frozen : null,
    window: text(p.window),
    model: text(p.model),
    features: strings(p.features),
    intervalMethod: text(p.interval_method),
    calibration: text(p.calibration),
    baseline: span(body.baseline),
    reporting: span(body.reporting),
    role: text(body.role),
    option: text(body.option),
    temperature: text(body.temperature),
    humidity: text(body.humidity),
    candidates: strings(body.candidates),
    mdsKwh: num(body.mds_kwh),
    confidence: num(body.confidence),
  };
}

// --- The measured fixes ----------------------------------------------------------------------------------------------

/** A range and the verdict of one measurement; the real-meter range is the stricter one. */
export interface Measure {
  kwh: number;
  low: number;
  high: number;
  /** Share of the meter's cooling in the window, percent. */
  pct: number | null;
  verdict: string | null;
  reason: string | null;
  /** The range calibrated on real meters, and whether it includes zero. */
  realLow: number | null;
  realHigh: number | null;
  realIncludesZero: boolean;
}

export interface MeterName {
  id: string;
  /** What the meter measures, in plain words: "First-floor classrooms air unit". */
  words: string;
}

/** The same measurement at the whole-building meter. Its range is null when that meter has too few no-fix units to calibrate one. */
export interface Whole extends Omit<Measure, "low" | "high"> {
  meter: MeterName;
  low: number | null;
  high: number | null;
}

export interface Fix extends Measure {
  id: string;
  title: string;
  meter: MeterName;
  /** The same measurement at the whole-building meter; null when the fix is measured there already. */
  whole: Whole | null;
  window: string | null;
  from: string;
  to: string;
  simulated: boolean;
  qar: number | null;
  tariff: number | null;
  calibrationSet: string | null;
  calibrationCoveragePct: number | null;
  /** The no-fix units of the plan's own twin and meter role that calibrated the range. */
  calibrationUnits: number | null;
  /** The committed report the range's calibration comes from. */
  calibrationReport: string | null;
  plan: Plan;
}

/**
 * A meter in words, from what it meters: "First-floor classrooms air unit", "Lecture Hall whole building". A unit
 * whose name already says it is a unit ("Pool hall dehumidification unit") keeps its name.
 */
export function meterWords(id: string, target: string | null, kind: string | null): string {
  if (!target) return id;
  if (kind === "AHU") return /\bunit$/i.test(target) ? target : `${target} air unit`;
  if (kind === "Building") return `${target} (whole building)`;
  return target;
}

function meterOf(value: unknown): MeterName | null {
  const m = obj(value, "a meter");
  const id = text(m.id);
  return id ? { id, words: meterWords(id, text(m.target), text(m.target_kind)) } : null;
}

function realOf(low: unknown, high: unknown, flag: unknown) {
  return { realLow: num(low), realHigh: num(high), realIncludesZero: flag === true };
}

/** `web_savings_outcomes`: one row per measured fix, newest first. */
export function fixesOf({ rows }: Pick<RunResult, "rows">): Fix[] {
  return rows.map((row: Row) => {
    const o = obj(row.outcome, "an outcome");
    const meter = meterOf(row.meter);
    if (!meter) throw new Error(`the outcome of ${id(row)} names no meter`);
    const w = obj(row.whole_building, "the whole-building result");
    const wholeMeter = meterOf(w);
    const wholeKwh = num(w.saved_kwh);
    const whole: Whole | null =
      wholeMeter && wholeKwh !== null
        ? {
            meter: wholeMeter,
            kwh: wholeKwh,
            low: num(w.ci_low_cal),
            high: num(w.ci_high_cal),
            pct: num(w.saved_pct),
            verdict: text(w.verdict),
            reason: text(w.verdict_reason),
            ...realOf(w.ci_low_real, w.ci_high_real, w.real_includes_zero),
          }
        : null;
    return {
      id: id(row),
      title: text(row.title) ?? id(row),
      meter,
      kwh: need(num(o.saved_kwh_elec), "saving"),
      low: need(num(o.ci_low_cal_elec), "low end"),
      high: need(num(o.ci_high_cal_elec), "high end"),
      pct: num(o.saved_pct),
      verdict: text(o.verdict),
      reason: text(o.verdict_reason),
      ...realOf(o.ci_low_real, o.ci_high_real, o.real_includes_zero),
      whole,
      window: text(o.window),
      from: text(o.reporting_start) ?? "",
      to: text(o.reporting_end) ?? "",
      simulated: o.simulated === true,
      qar: num(o.saved_qar),
      tariff: num(o.tariff_qar_per_kwh),
      calibrationSet: text(o.calibration_set),
      calibrationCoveragePct: num(o.calibration_coverage_pct),
      calibrationUnits: num(o.n_calibration),
      calibrationReport: text(o.calibration_report),
      plan: planOf(row.plan),
    };
  });
}

// --- Approved, not yet measured ----------------------------------------------------------------------------------

export interface Waiting {
  id: string;
  title: string;
  appliedTo: string[];
  /** What will be measured, when a plan has been frozen on the work order. */
  plan: { version: number | null; window: string | null; model: string | null; meter: string | null; start: Date | null } | null;
}

/** The day a work order's measuring starts (the `start` of its plan, an ISO instant), or null. */
function startOf(v: unknown): Date | null {
  const t = text(v);
  if (t === null) return null;
  const at = new Date(t.replace(/\[.*\]$/, ""));
  return Number.isNaN(at.getTime()) ? null : at;
}

/** `web_savings_waiting`. */
export function waitingOf({ rows }: Pick<RunResult, "rows">): Waiting[] {
  return rows.map((row) => {
    const p = obj(row.plan, "a plan");
    const frozen = num(p.version) !== null || text(p.window) !== null;
    return {
      id: id(row),
      title: text(row.title) ?? id(row),
      appliedTo: strings(row.applied_to),
      plan: frozen ? { version: num(p.version), window: text(p.window), model: text(p.model), meter: text(p.meter), start: startOf(p.start) } : null,
    };
  });
}

// --- savings.json: the daily series --------------------------------------------------------------------------------

export interface Day {
  day: string;
  baseline: number;
  actual: number;
}

export interface Shade {
  from: string;
  to: string;
  kind: "break" | "ramadan";
}

export interface FixSeries {
  meter: string;
  window: string;
  /** The committed file the days were copied from. */
  origin: string | null;
  reporting: [string, string];
  days: Day[];
  shades: Shade[];
}

/** The bundle's `savings.json`, by fix id, exactly as the export wrote it. */
export function seriesOf(json: unknown): Map<string, FixSeries> {
  const root = obj(json, "savings.json");
  if (root.format !== SAVINGS_FORMAT) throw new Error(`savings.json is ${String(root.format)}, not ${SAVINGS_FORMAT}`);
  const fixes = obj(root.fixes, "its fixes");
  return new Map<string, FixSeries>(
    Object.entries(fixes).map(([id, value]): [string, FixSeries] => {
      const f = obj(value, `the series of ${id}`);
      const reporting = span(f.reporting);
      if (!reporting || !Array.isArray(f.days) || !Array.isArray(f.calendar)) throw new Error(`savings.json lacks the series of ${id}`);
      return [
        id,
        {
          meter: text(f.meter) ?? "",
          window: text(f.window) ?? "",
          origin: text(f.source),
          reporting,
          days: f.days.map((d: unknown) => {
            const [day, baseline, actual] = d as [string, number, number];
            return { day, baseline, actual };
          }),
          shades: f.calendar.map((c: unknown) => {
            const [from, to, kind] = c as [string, string, Shade["kind"]];
            return { from, to, kind };
          }),
        },
      ];
    }),
  );
}

// --- The interval's coverage -------------------------------------------------------------------------------------------

export interface Coverage {
  /** The no-fix units the plan's range was calibrated on: held / total, in percent. */
  placebo: { covered: number; units: number; pct: number } | null;
  /** The same range on real meters. */
  real: { covered: number; units: number; pct: number } | null;
  /**
   * The real meters whose baseline meets Guideline 14: the ones the Outcome's real-meter range is calibrated on
   * (`savings_interval.sensitivity.all_units`), fewer than the meters the coverage is counted on.
   */
  realRangeUnits: number | null;
  targetPct: number;
}

/**
 * Why the building meter's figure differs from the unit's, in one line from the two recorded figures: each meter is
 * measured against its own baseline, and the building's also carries everything else in the building.
 */
export function wholeNote(fix: Pick<Fix, "kwh">, whole: Pick<Whole, "kwh" | "low" | "high">): string {
  if (Math.sign(whole.kwh) !== Math.sign(fix.kwh))
    return "The building meter reads the other way: it also carries everything else that changed in the building over the year, which hides this fix.";
  const way = whole.kwh < fix.kwh ? "less" : "more";
  const inside = whole.low !== null && whole.high !== null && fix.kwh >= whole.low && fix.kwh <= whole.high;
  return `The building meter reads ${int(Math.abs(fix.kwh - whole.kwh))} kWh ${way}: each meter has its own baseline, and the building's also carries the rest of the building.${inside ? " The unit's figure is inside the building's range." : ""}`;
}

/**
 * How often the range held with no change made, on the plan's own no-fix units and on real meters (`proofs.json`).
 *
 * `own` is the evidence the Outcome records: the units of the plan's own twin and meter role and their coverage.
 * It wins over the proof's window, which pools both twins' units of a role; the count held is the recorded share
 * of the recorded units.
 */
export function coverageOf(
  json: unknown,
  id: string,
  role: string | null,
  own: { units: number | null; pct: number | null } = { units: null, pct: null },
): Coverage {
  const real = proofsOf(json);
  const windows = obj(obj(json, "proofs.json").placebo_interval ?? {}, "the placebo proof").windows;
  const hit = Array.isArray(windows) ? windows.map((w) => obj(w, "a window")).find((w) => strings(w.plans).includes(id)) : undefined;
  const by = hit ? obj(hit.coverage, "its coverage") : null;
  const unit = by ? obj(by[role ?? "pooled"] ?? by.pooled, "its units") : null;
  const recorded = own.units !== null && own.pct !== null ? { covered: Math.round((own.units * own.pct) / 100), units: own.units, pct: own.pct } : null;
  const sensitivity = obj(obj(json, "proofs.json").savings_interval ?? {}, "the savings proof").sensitivity;
  const g14 = sensitivity ? obj(obj(sensitivity, "its sensitivity").all_units ?? {}, "its units") : null;
  return {
    placebo: recorded ?? (unit ? { covered: num(unit.covered) ?? 0, units: num(unit.units) ?? 0, pct: num(unit.coverage_pct) ?? 0 } : null),
    real: { covered: real.covered, units: real.units, pct: real.coveragePct },
    realRangeUnits: g14 ? num(g14.calibration_units) : null,
    targetPct: real.targetPct,
  };
}

// --- The read -----------------------------------------------------------------------------------------------------------

export interface SavingsData {
  fixes: Fix[];
  waiting: Waiting[];
  series: Map<string, FixSeries>;
  proofs: unknown;
  proofsFigures: Proofs;
  runs: { outcomes: RunResult; waiting: RunResult };
}

async function read(site: string): Promise<SavingsData> {
  const copy = await readCopy(site);
  const [outcomes, waiting, series, proofs] = await Promise.all([
    copy.run(READS.outcomes, { limit: LIMIT }),
    copy.run(READS.waiting, { limit: LIMIT }),
    bundleFile("savings.json", site).catch(() => null),
    bundleFile(SCREEN_READS.proofs.file, site),
  ]);
  const fixes = fixesOf(outcomes);
  // A bundle without savings.json has no measured fix to chart; a measured fix without its series is an error.
  if (fixes.length > 0 && series === null) throw new DataError("unreachable", "Barid could not load savings.json.");
  return {
    fixes,
    waiting: waitingOf(waiting),
    series: series === null ? new Map<string, FixSeries>() : seriesOf(series),
    proofs,
    proofsFigures: proofsOf(proofs),
    runs: { outcomes, waiting },
  };
}

const asError = (error: unknown) => (error instanceof Error ? error : new Error(String(error)));

/** The measured fixes and the approved ones waiting on the site's own copy, read again after every decision. */
export function useSavings(): Read<SavingsData> {
  const forced = forcedStateOf(useSearchParams()[0]);
  const site = useSite() === "hotel" ? HOTEL_SITE : SITE;
  const { phase, readable, decisions, error } = useYourCopy(site);
  const [state, setState] = useState<Read<SavingsData>>({ phase: "loading" });
  useEffect(() => {
    if (!readable) return;
    let live = true;
    read(site).then(
      (value) => {
        if (live) setState({ phase: "ready", value });
      },
      (failure: unknown) => {
        if (live) setState({ phase: "error", error: asError(failure) });
      },
    );
    return () => {
      live = false;
    };
  }, [site, phase, readable, decisions]);
  if (phase === "failed" && error) return { phase: "error", error };
  if (forced === "loading") return { phase: "loading" };
  if (forced === "error") return { phase: "error", error: new DataError("unreachable", unreachableText()) };
  if (forced === "empty" && state.phase === "ready") return { phase: "ready", value: { ...state.value, fixes: [], waiting: [] } };
  return state;
}
