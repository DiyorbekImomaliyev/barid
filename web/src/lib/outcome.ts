/**
 * How the explorer shows an Outcome. The fields, units and verdict rules are owned by
 * `barid.mv.outcome.OUTCOME_CONTRACT`; the views only display those values, never derive them.
 */

export type VerdictTone = "good" | "warning" | "neutral" | "critical";

export interface VerdictLook {
  /** Full label, e.g. for the Savings view's verdict panel. */
  label: string;
  /** Badge-sized label. */
  short: string;
  tone: VerdictTone;
  /** What the verdict means, in words (the rules in barid.mv.outcome). */
  meaning: string;
}

export const VERDICTS: Readonly<Record<string, VerdictLook>> = {
  verified: {
    label: "Verified",
    short: "Verified",
    tone: "good",
    meaning: "The saving's interval excludes zero and the baseline meets every Guideline 14 test.",
  },
  verified_not_g14_compliant: {
    label: "Verified, not Guideline 14-compliant",
    short: "Verified, not G14",
    tone: "warning",
    meaning:
      "The saving is real by the model's own uncertainty, but the baseline or the savings uncertainty misses a Guideline 14 test, so it is not a compliant result.",
  },
  inconclusive: {
    label: "Inconclusive",
    short: "Inconclusive",
    tone: "neutral",
    meaning: "The interval includes zero: the saving cannot be told apart from the baseline's scatter.",
  },
  increased: {
    label: "Energy use increased",
    short: "Increased",
    tone: "critical",
    meaning: "The whole interval is below zero: energy use rose beyond the baseline's uncertainty.",
  },
};

/** Soft background and text colour per verdict tone, for the larger verdict panel. */
export const VERDICT_SURFACE: Readonly<Record<VerdictTone, string>> = {
  good: "bg-good-soft text-good-text",
  warning: "bg-warning-soft text-warning-text",
  neutral: "bg-surface-3 text-fg-2",
  critical: "bg-critical-soft text-critical-text",
};

/** Text colour of the verdict's own words. */
export const VERDICT_TEXT: Readonly<Record<VerdictTone, string>> = {
  good: "text-good-text",
  warning: "text-warning-text",
  neutral: "text-fg",
  critical: "text-critical-text",
};

export function verdictLook(verdict: string | null | undefined): VerdictLook | null {
  if (!verdict) return null;
  return VERDICTS[verdict] ?? { label: verdict, short: verdict, tone: "neutral", meaning: "" };
}

/** ASHRAE Guideline 14 hourly limits the verdict applies (`barid.stats.metrics.HOURLY`). */
export const G14_HOURLY = { cvRmsePct: 30, nmbePct: 10, fsu68Pct: 50 } as const;

/** The Outcome's energy unit as the contract writes it: "kWh_th" (chilled water) or "kWh". */
export const energyUnit = (unit: string | null | undefined): string => unit ?? "kWh";

/** A conversion factor as given, with at least two decimals: 0.90, 0.4606, 0.13. */
export function formatFactor(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return "–";
  return value.toLocaleString("en", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
}
