import type { Campus, QueryRun } from "@/data/types";
import type { PathHop } from "@/scene/contract";

/** One hop of "Why Barid thinks so" and of "Play the reasoning". Every sentence is a store fact. */
export interface Hop extends PathHop {
  title: string;
  /** Graph ids, shown small after the title. */
  ids: string;
  fact: string;
  /** The one short fact the hop list shows; `fact` opens on focus or during Play. */
  short: string;
  run: QueryRun | null;
  /** What the hop is about, so the lanes can join in while it plays: rooms draw the waste bands, the timetable pulses the calendar. */
  role: string;
}

const SCHEDULE_WORDS: Record<string, string> = {
  teaching: "Teaching timetable",
  teaching_break_setback: "Teaching timetable, empty rooms warmer on break days",
  office: "Office timetable",
  laboratory: "Laboratory timetable",
  always: "Always-on timetable",
};

export const scheduleWords = (name: string | undefined) => (name ? (SCHEDULE_WORDS[name] ?? `${name} timetable`) : "Its timetable");

/** The timetable a unit follows on `day` (follows rows carry from/until dates). */
export function activeSchedule(c: Campus, units: string[], day: string) {
  const f = c.follows.find((x) => units.includes(x.unit) && (!x.from || x.from <= day) && (!x.until || x.until >= day));
  return c.schedules.find((s) => s.id === f?.schedule);
}
