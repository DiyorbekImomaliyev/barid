import type { CampusState } from "@/data/campus";
import type { Finding } from "@/data/model";
import { localDay } from "@/data/time";
import { day, weekday } from "@/lib/format";

/** The first break day after `after` (default: the as-of day) on a meter, from the daily calendar. */
function nextBreakDay(cs: CampusState, meter: string, after = localDay(cs.asOf.getTime() - 1)): string | null {
  return (
    cs.data.daily
      .filter((d) => d.meter === meter && d.day > after && d.day_type === "break")
      .map((d) => d.day)
      .sort()[0] ?? null
  );
}

/**
 * The day an approved change takes effect. The store's recorded start when there is one (I2: 4 Jan 2026),
 * else the next break day for a break-day standby; null when the change waits for the site team.
 */
export function appliesOn(cs: CampusState, finding: Finding): string | null {
  if (finding.id === "J-e8ced5148a09") return null;
  // Barid suggests Engineering after the Lecture Hall, so it applies on the first break day after the Lecture Hall's start.
  if (finding.id === "J-32793b7bbe65") {
    const lh = cs.findings.find((f) => f.id === "J-3b8f8a29288e");
    const lhStart = lh ? appliesOn(cs, lh) : null;
    return nextBreakDay(cs, "ENG-M-CHW", lhStart ?? undefined);
  }
  const start = (finding.intervention as { start?: string } | null | undefined)?.start;
  if (start) return start;
  const code = cs.data.campus.buildings.find((b) => b.id === finding.building)?.code ?? "LH";
  return nextBreakDay(cs, `${code}-M-CHW`);
}

/** "Sun 4 Jan". */
export const onDay = (iso: string | null): string => {
  if (!iso) return "";
  const d = new Date(`${iso}T12:00:00+03:00`);
  return `${weekday(d)} ${day(d)}`;
};

/**
 * The first result of a measurement, from the calendar in the data: the day after the first run of
 * break days from the day the fix applies (the change only acts on break days, so nothing can be measured before).
 */
export function firstResultOn(cs: CampusState, finding: Finding): string | null {
  const from = appliesOn(cs, finding);
  if (!from) return null;
  const code = cs.data.campus.buildings.find((b) => b.id === finding.building)?.code ?? "LH";
  const days = cs.data.daily.filter((d) => d.meter === `${code}-M-CHW` && d.day >= from).sort((p, q) => p.day.localeCompare(q.day));
  const first = days.findIndex((d) => d.day_type === "break");
  if (first < 0) return null;
  const after = days.slice(first).find((d) => d.day_type !== "break");
  return after?.day ?? null;
}
