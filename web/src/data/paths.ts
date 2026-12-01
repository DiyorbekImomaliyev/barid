import type { Facts } from "@/data/facts";
import type { Finding } from "@/data/model";
import type { Names } from "@/data/names";
import type { QueryRun } from "@/data/types";
import type { HopTarget, PathHop } from "@/scene/contract";
import type { CampusData } from "@/data/source";
import { dateFormat } from "@/lib/format";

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

const PREFER: Record<string, string[]> = {
  plant: ["fdd_blast_radius", "agent_equipment"],
  ets: ["agent_fault_detail", "agent_equipment", "fdd_blast_radius"],
  ahu: ["agent_equipment", "agent_fault_detail"],
  zones: ["agent_energy_by_day_type", "agent_zone_occupancy", "agent_faults"],
  rooms: ["agent_zone_occupancy", "agent_faults", "agent_fault_detail"],
  timetable: ["agent_calendar"],
};

const hhmm = (min: number) => `${String(Math.floor(min / 60)).padStart(2, "0")}:${String(min % 60).padStart(2, "0")}`;
const dayMonth = (iso: string) => dateFormat({ day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(`${iso}T00:00:00Z`));

const SCHEDULE_WORDS: Record<string, string> = {
  teaching: "Teaching timetable",
  teaching_break_setback: "Teaching timetable, empty rooms warmer on break days",
  office: "Office timetable",
  laboratory: "Laboratory timetable",
  always: "Always-on timetable",
};

export const scheduleWords = (name: string | undefined) => (name ? (SCHEDULE_WORDS[name] ?? `${name} timetable`) : "Its timetable");

/** The timetable a unit follows on `day` (follows rows carry from/until dates). */
export function activeSchedule(c: CampusData["campus"], units: string[], day: string) {
  const f = c.follows.find((x) => units.includes(x.unit) && (!x.from || x.from <= day) && (!x.until || x.until >= day));
  return c.schedules.find((s) => s.id === f?.schedule);
}

export function pathOf(data: CampusData, finding: Finding, names: Names, facts: Facts): Hop[] {
  const c = data.campus;
  const building = c.buildings.find((b) => b.id === finding.building);
  const code = building?.code ?? "";
  const ets = c.ets.find((e) => e.building === finding.building);
  const zones = c.zones.filter((z) => finding.zones.includes(z.id));
  const ahus = [...new Set(zones.map((z) => z.ahu).filter((a): a is string => Boolean(a)))].sort();
  const rooms = c.rooms.filter((r) => finding.zones.includes(r.zone));
  const etsZones = c.zones.filter((z) => (z.ahu ? c.ahus.find((a) => a.id === z.ahu)?.ets === ets?.id : false) || z.ets === ets?.id);
  const today = new Date(facts.asOf.getTime() + 3 * 3_600_000).toISOString().slice(0, 10);
  const schedule = activeSchedule(c, ahus, today);
  const breakHours =
    schedule?.break_start_min[0] !== undefined && schedule.break_end_min[0] !== undefined
      ? `${hhmm(schedule.break_start_min[0])} to ${hhmm(schedule.break_end_min[0])}`
      : null;
  const used = new Set<string>();
  const runFor = (kind: string): QueryRun | null => {
    for (const q of PREFER[kind] ?? []) {
      const r = finding.runs.find((x) => x.query === q && !used.has(x.query));
      if (r) {
        used.add(r.query);
        return r;
      }
    }
    return null;
  };
  const meterRows = data.daily.filter((d) => d.meter === `${code}-M-CHW` && d.day < facts.lh.first);
  const lastTerm = [...meterRows].reverse().find((d) => d.day_type === "term")?.day;
  const nextTerm = c.events.filter((e) => e.kind === "academic_term" && e.first_day > facts.lh.first).sort((p, q) => p.first_day.localeCompare(q.first_day))[0];
  const auditoria = rooms.filter((r) => r.name.startsWith("Auditorium")).map((r) => r.name.replace("Auditorium ", ""));
  const classrooms = rooms.filter((r) => r.name.startsWith("Classroom")).length;
  const roomWords = [
    auditoria.length ? `Auditoria ${auditoria.join(" and ")}` : null,
    classrooms ? `${String(classrooms)} classrooms` : null,
    rooms.length - auditoria.length - classrooms > 0 ? `${String(rooms.length - auditoria.length - classrooms)} other rooms` : null,
  ]
    .filter(Boolean)
    .join(", ");

  const hop = (n: number, title: string, ids: string, fact: string, at: HopTarget, kind: string, short: string): Hop => ({
    n,
    label: title,
    title,
    ids,
    fact,
    short,
    at,
    run: runFor(kind),
    role: kind,
  });
  const hops: Hop[] = [
    hop(
      1,
      names.plant,
      c.plant.id,
      `Supplies chilled water to all ${String(c.ets.length)} buildings.`,
      { kind: "plant" },
      "plant",
      `Chilled water for ${String(c.ets.length)} buildings`,
    ),
    hop(
      2,
      ets ? names.ets(ets.id) : "Cooling station",
      ets?.id ?? "",
      `Feeds the ${String(etsZones.length)} room groups in ${building?.name ?? "the building"}.`,
      { kind: "ets", building: finding.building },
      "ets",
      `Feeds ${String(etsZones.length)} room groups`,
    ),
    hop(
      3,
      names.ahus(ahus),
      ahus.join(", "),
      breakHours ? `Follow the ${scheduleWords(schedule?.name).toLowerCase()}: ${breakHours} on break days.` : "Run on their own timetable.",
      { kind: "ahu", ahus },
      "ahu",
      breakHours ? `${breakHours.replace(" to ", "–")} on break days` : "Own timetable",
    ),
    hop(
      4,
      `${String(zones.length)} room ${zones.length === 1 ? "group" : "groups"}`,
      zones.map((z) => z.id).join(", "),
      `${zones.map((z) => names.zone(z.id)).join(", ")}. Cooled with nobody booked.`,
      { kind: "zones", zones: finding.zones },
      "zones",
      "Cooled with nobody booked",
    ),
    hop(
      5,
      `${String(rooms.length)} rooms`,
      roomWords,
      lastTerm ? `No classes and no bookings since term ended on ${dayMonth(lastTerm)}.` : "No classes booked.",
      { kind: "zones", zones: finding.zones },
      "rooms",
      lastTerm ? `No classes since ${dayMonth(lastTerm)}` : "No classes booked",
    ),
  ];
  if (nextTerm)
    hops.push(
      hop(
        6,
        "Timetable",
        "Winter break",
        `Break from ${dayMonth(facts.lh.first)}. ${nextTerm.name} starts ${dayMonth(nextTerm.first_day)}.`,
        // The timetable hop points at the air units it drives, not a box around the building.
        { kind: "schedule", ahus },
        "timetable",
        `Break until ${dayMonth(nextTerm.first_day)}`,
      ),
    );
  return hops;
}
