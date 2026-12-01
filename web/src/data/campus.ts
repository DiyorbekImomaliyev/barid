import { useData } from "@/data/use-data";
import { factsOf, type Facts } from "@/data/facts";
import type { F } from "@/data/facts";
import { findingsAt, findingTwin, twinAt, type Finding, type Twin } from "@/data/model";
import { namesOf, type Names } from "@/data/names";
import { STOPPED } from "@/data/slip";
import { usePrices } from "@/data/prefs";
import { CAMPUS_FIELDS, sampleCampus, type CampusData } from "@/data/source";

export interface CampusState {
  data: CampusData;
  asOf: Date;
  facts: Facts;
  names: Names;
  /** Raw alarms at the as-of time (counts only). */
  alarms: Twin;
  /** Colours for the model: findings with a card only. */
  twin: Twin;
  findings: Finding[];
  /** "Needs you", largest figure first. */
  needs: Finding[];
}

/**
 * A finding's one headline figure is electricity in kWh (money is small next
 * to what such a product costs, so it never leads); money follows once, small, in US dollars by default. One period in
 * words and one of two basis words: measured (from the meters) or estimate (a projection). "Verified" is a state of a
 * fix (a chip or a step), never a basis.
 * - "year": every open finding, what fixing it is worth in a year. A break-day waste is its money per break day so far
 *   times the break days in the last 12 months (estimate); the fix that stopped working is the saving it measured (measured).
 * - "window": a fixed fault, the waste while it ran (estimate). No saving is claimed for it.
 * - "saved": a fix's measured saving, "saved this year" (the measurement ends today).
 * - "none": no figure the data can back, with the reason.
 * `share` is the figure as a share of the building's cooling, said with its base in the figure's detail only.
 * `soFar` is what an open finding has wasted so far, said under the figure, never as a second headline.
 */
export type Basis = "measured" | "estimate";
export type Money =
  | { kind: "year" | "window" | "saved"; kwh: F; qar: F; share: F | null; basis: Basis; frame: string; soFar: { kwh: F; qar: F; days: F } | null }
  | { kind: "none"; why: string };

/** The frame when no period is known (and the screen-reader word in compact rows). */
export const FRAME: Record<Money["kind"], string> = {
  year: "a year",
  window: "wasted while it ran",
  saved: "saved",
  none: "No saving estimated",
};

/** The store's day words, in the reader's ("closed" days are the campus weekend, Friday and Saturday). */
export const dayWordOf = (w: string) => (w === "closed" ? "weekend" : w);

/**
 * The store's saving note in the manager's words.
 * "EST-1d…: not estimable. A saturated coil is …" -> "A saturated coil is …".
 */
export const plainNote = (note: string) =>
  note.includes("zone_standby: not quantified")
    ? "No yearly estimate: Barid's method counts only teaching rooms with no class booked, and these rooms have none."
    : note.replace(/^EST-[0-9a-f]+[^:]*:\s*(not estimable\.|not quantified;?)\s*/i, "").replace(/^\w/, (c) => c.toUpperCase());

export function moneyOf(f: Finding, facts: Facts): Money {
  const i1 = facts.i1;
  if (f.group === "saved" && i1) return { kind: "saved", kwh: i1.elec, qar: i1.qar, share: i1.share, basis: "measured", frame: "saved this year", soFar: null };
  const w = facts.windows.get(f.id);
  if (w)
    return {
      kind: "window",
      kwh: w.elec,
      qar: w.qar,
      share: w.share,
      basis: "estimate",
      frame: `wasted over the ${w.days.text} ${dayWordOf(w.dayWord)} days it ran`,
      soFar: null,
    };
  // The fix that stopped working puts its own measured yearly saving at risk, one number for one fix.
  if (f.id === STOPPED && i1) return { kind: "year", kwh: i1.elec, qar: i1.qar, share: i1.share, basis: "measured", frame: FRAME.year, soFar: null };
  if (f.group === "needs-you") {
    const ex = facts.byBuilding.get(f.building) ?? facts.lh;
    return {
      kind: "year",
      kwh: ex.yearElec,
      qar: ex.year,
      share: ex.share,
      basis: "estimate",
      frame: FRAME.year,
      soFar: { kwh: ex.elec, qar: ex.qar, days: ex.days },
    };
  }
  const note = f.judgment.saving_note ?? "";
  return { kind: "none", why: note ? plainNote(note) : "The agent did not estimate a saving for this finding." };
}

/** The money as one number for sorting ("none" sorts last). */
export const moneyValue = (m: Money) => (m.kind === "none" ? -1 : m.kwh.value);

const cache = new WeakMap<CampusData, Map<number, CampusState>>();

/** Computed once per dataset and rate (Settings can change the rate; every money figure follows). */
function derive(data: CampusData, tariff: number | null): CampusState {
  const byRate = cache.get(data) ?? new Map<number, CampusState>();
  cache.set(data, byRate);
  const hit = byRate.get(tariff ?? 0);
  if (hit) return hit;
  const asOf = new Date(data.meta.as_of);
  const facts = factsOf(data, tariff);
  const names = namesOf(data);
  const alarms = twinAt(data, asOf);
  const findings = findingsAt(data, alarms, facts);
  // Sorted by the figure the card shows, largest first: the order says exactly what its label says.
  const needs = findings.filter((f) => f.group === "needs-you").sort((p, q) => moneyValue(moneyOf(q, facts)) - moneyValue(moneyOf(p, facts)));
  const twin = findingTwin(alarms, findings, data);
  const state = { data, asOf, facts, names, alarms, twin, findings, needs };
  byRate.set(tariff ?? 0, state);
  return state;
}

/** Everything a campus screen derives from the data, computed once per dataset and rate. */
export function useCampus(): CampusState {
  const data = sampleCampus(useData(CAMPUS_FIELDS));
  const { tariff } = usePrices();
  return derive(data, tariff);
}
