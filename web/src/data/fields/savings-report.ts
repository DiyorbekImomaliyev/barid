import { useEffect, useState } from "react";

import { openYourCopy } from "@/data/commands";
import { factorsFromSentence, type Factors } from "@/data/fields/about";
import { bundleFile } from "@/data/fields/bundle";
import type { Read } from "@/data/fields/today";
import type { QueryId } from "@/relate/catalogue";
import type { Row, RunResult } from "@/relate/types";

/**
 * The measurement report's own read, run when the report is opened and never before: the Outcome's fit, its saving in
 * the meter's own unit and its conversion factors (`mv_outcomes` on the visitor's copy), and the catalogue's words for
 * each of those columns (`catalog.json`), so every figure is named as the catalogue names it.
 *
 * The rest of the report (the saving in electricity, the plan, the ranges, the days) is the Savings read already on
 * screen. A column the catalogue does not return here is left out, never typed.
 */

export const REPORT_QUERY = "mv_outcomes" satisfies QueryId;
const LIMIT = 50;

type Obj = Record<string, unknown>;

const text = (v: unknown): string | null => (typeof v === "string" && v !== "" ? v : null);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const strings = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
const flag = (v: unknown): boolean | null => (typeof v === "boolean" ? v : null);

/** The figures `mv_outcomes` records for one fix, in the meter's own unit. */
export interface ReportFit {
  action: string | null;
  appliedTo: string[];
  /** The unit of `saved`, `low` and `high`: "kWh_th" on a chilled-water meter. */
  unit: string | null;
  meterKind: string | null;
  saved: number | null;
  low: number | null;
  high: number | null;
  confidence: number | null;
  cvRmse: number | null;
  nmbe: number | null;
  meetsG14: boolean | null;
  fsu68: number | null;
  method: string | null;
  tco2: number | null;
  /** The conversion factors as the Outcome words them; null when the sentence has another shape. */
  factors: Factors | null;
}

export interface ReportRead {
  fit: ReportFit | null;
  /** What each column means, as the catalogue entry says. */
  words: Readonly<Record<string, string>>;
  run: RunResult;
}

export function fitOf(row: Row | undefined): ReportFit | null {
  if (!row) return null;
  const sentence = text(row.impact_assumptions);
  return {
    action: text(row.action),
    appliedTo: strings(row.applied_to),
    unit: text(row.unit),
    meterKind: text(row.meter_kind),
    saved: num(row.saved_kwh),
    low: num(row.ci_low),
    high: num(row.ci_high),
    confidence: num(row.confidence),
    cvRmse: num(row.cv_rmse),
    nmbe: num(row.nmbe),
    meetsG14: flag(row.baseline_meets_g14),
    fsu68: num(row.fsu_68),
    method: text(row.method),
    tco2: num(row.saved_tco2),
    factors: sentence ? factorsFromSentence(sentence) : null,
  };
}

/** The `returns` words of one catalogue entry, without their closing full stop. */
export function wordsOf(catalog: unknown, id: string): Record<string, string> {
  const queries = (catalog as Obj | null)?.queries;
  const entry = Array.isArray(queries) ? (queries as Obj[]).find((q) => q.id === id) : undefined;
  const returns = (entry?.meta as Obj | undefined)?.returns;
  if (!returns || typeof returns !== "object") return {};
  return Object.fromEntries(
    Object.entries(returns as Obj)
      .map(([k, v]): [string, string | null] => [k, text(v)])
      .filter((e): e is [string, string] => e[1] !== null)
      .map(([k, v]) => [k, v.replace(/\.$/, "")]),
  );
}

async function read(site: string, fix: string): Promise<ReportRead> {
  const copy = await openYourCopy(site);
  const [run, catalog] = await Promise.all([copy.run(REPORT_QUERY, { limit: LIMIT }), bundleFile("catalog.json", site)]);
  return { fit: fitOf(run.rows.find((r) => r.intervention === fix)), words: wordsOf(catalog, REPORT_QUERY), run };
}

/** The report's read for one fix, started when the report opens. */
export function useReport(site: string, fix: string): Read<ReportRead> {
  const [state, setState] = useState<{ key: string; read: Read<ReportRead> }>({ key: "", read: { phase: "loading" } });
  const key = `${site}/${fix}`;
  useEffect(() => {
    let live = true;
    read(site, fix).then(
      (value) => {
        if (live) setState({ key, read: { phase: "ready", value } });
      },
      (failure: unknown) => {
        if (live) setState({ key, read: { phase: "error", error: failure instanceof Error ? failure : new Error(String(failure)) } });
      },
    );
    return () => {
      live = false;
    };
  }, [site, fix, key]);
  return state.key === key ? state.read : { phase: "loading" };
}
