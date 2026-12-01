import { moneyOf, type CampusState, type Money } from "@/data/campus";
import type { Decision } from "@/data/decisions";
import { parseTime, type Finding } from "@/data/model";
import { day, dayYear, isoDay, time } from "@/lib/format";

/** Where a finding stands, for Today's "All" and the record view. Audit is who decided what, and when. */
export type Standing = "open" | "approved" | "fixed" | "dismissed";

export const STANDING_WORD: Record<Standing, string> = { open: "Open", approved: "Approved", fixed: "Fixed", dismissed: "Dismissed" };

export interface RegisterRow {
  finding: Finding;
  standing: Standing;
  money: Money;
  /** The date that goes with the standing: found, approved, fixed or dismissed. */
  date: Date | null;
  dateText: string;
  /** A state the store cannot hold yet, shown with the local "Sample" mark. */
  sample: boolean;
}

/** A date in the as-of year reads "17 Dec"; any other year carries it ("30 Nov 2024"). */
export function shortDate(d: Date, asOf: Date): string {
  return dayYear(d).endsWith(String(asOf.getFullYear())) ? day(d) : dayYear(d);
}

/** When a fixed finding was fixed: a verified fix's start, otherwise the day its last fault stopped. */
export function fixedOn(f: Finding): Date | null {
  if (f.group === "saved" && f.intervention?.start) return isoDay(f.intervention.start.slice(0, 10));
  const ends = f.faults.map((x) => x.resolved_at).filter((x): x is string => Boolean(x));
  return ends.length ? new Date(Math.max(...ends.map((x) => parseTime(x).getTime()))) : null;
}

export function registerOf(cs: CampusState, decisions: Map<string, Decision>): RegisterRow[] {
  const rows = cs.findings.map((f): RegisterRow => {
    const d = decisions.get(f.id);
    const money = moneyOf(f, cs.facts);
    if (d) {
      const standing: Standing = d.kind === "approved" ? "approved" : "dismissed";
      return { finding: f, standing, money, date: d.at, dateText: `${STANDING_WORD[standing]} ${time(d.at)}`, sample: false };
    }
    if (f.group === "needs-you") {
      return { finding: f, standing: "open", money, date: f.firstSeen, dateText: f.firstSeen ? `Found ${shortDate(f.firstSeen, cs.asOf)}` : "", sample: false };
    }
    if (f.group === "dismissed") {
      return { finding: f, standing: "dismissed", money, date: null, dateText: `Dismissed ${cs.data.annotations.dismissed.at.split(",")[0] ?? ""}`, sample: true };
    }
    const on = fixedOn(f);
    return { finding: f, standing: "fixed", money, date: on, dateText: on ? `Fixed ${shortDate(on, cs.asOf)}` : "Fixed", sample: false };
  });
  const order: Record<Standing, number> = { open: 0, approved: 1, fixed: 2, dismissed: 3 };
  const money = (m: Money) => (m.kind === "none" ? -1 : m.qar.value);
  return rows.sort(
    (p, q) =>
      order[p.standing] - order[q.standing] || (p.standing === "open" ? money(q.money) - money(p.money) : (q.date?.getTime() ?? 0) - (p.date?.getTime() ?? 0)),
  );
}
