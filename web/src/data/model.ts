import type { Facts } from "@/data/facts";
import type { Campus, DayRow, Fault, Intervention, Judgment, Outcome, QueryRun } from "@/data/types";
import type { CampusData } from "@/data/source";
import { dateFormat } from "@/lib/format";

export type Status = "fault" | "waste" | "verify" | "ok" | "dismissed";

/** Attention order: a group shows the highest of its members (Carbon). */
export const STATUS_RANK: Record<Status, number> = { fault: 5, waste: 4, verify: 3, ok: 2, dismissed: 1 };

export const STATUS_WORD: Record<Status, string> = {
  fault: "Fault",
  waste: "Wasting",
  verify: "Verifying",
  ok: "Saved",
  dismissed: "Dismissed",
};

/** Rules about wasted energy; every other rule is a fault (broken equipment or comfort at risk). */
const WASTE_RULES = new Set(["zone_overcooled_unscheduled", "ahu_cooling_on_weekend", "ahu_cooling_ramadan_offhours", "ahu_fan_on_unoccupied"]);

export function faultStatus(f: Fault): Status {
  return WASTE_RULES.has(f.rule_id) ? "waste" : "fault";
}

export function highest(statuses: Iterable<Status | null>): Status | null {
  let best: Status | null = null;
  for (const s of statuses) if (s && (!best || STATUS_RANK[s] > STATUS_RANK[best])) best = s;
  return best;
}

/** Store temporals look like 2025-12-21T07:00+03:00[Asia/Qatar]. */
export function parseTime(text: string): Date {
  return new Date(text.replace(/\[.*\]$/, ""));
}

export function isOpenAt(f: Fault, t: Date): boolean {
  const start = parseTime(f.first_seen);
  const end = f.resolved_at ? parseTime(f.resolved_at) : null;
  return start <= t && (!end || end > t);
}

export interface Twin {
  asOf: Date;
  openFaults: Fault[];
  zoneStatus: Map<string, Status>;
  floorStatus: Map<string, Status>;
  buildingStatus: Map<string, Status>;
  floorFaults: Map<string, Fault[]>;
}

/** Status of every zone, floor and building at one moment. */
export function twinAt(data: CampusData, asOf: Date, empty = false): Twin {
  const openFaults = empty ? [] : data.faults.filter((f) => isOpenAt(f, asOf));
  const zoneFloor = new Map(data.campus.zones.map((z) => [z.id, z.floor]));
  const floorBuilding = new Map(data.campus.floors.map((f) => [f.id, f.building]));
  const zoneStatus = new Map<string, Status>();
  const floorFaults = new Map<string, Fault[]>();
  for (const f of openFaults) {
    const s = faultStatus(f);
    const zones = f.equipment_kind === "Zone" ? [f.equipment] : f.zones;
    for (const z of zones) {
      zoneStatus.set(z, highest([s, zoneStatus.get(z) ?? null]) ?? s);
      const floor = zoneFloor.get(z);
      if (floor) {
        const list = floorFaults.get(floor) ?? [];
        if (!list.includes(f)) list.push(f);
        floorFaults.set(floor, list);
      }
    }
  }
  const floorStatus = new Map<string, Status>();
  for (const [floor, faults] of floorFaults) {
    const s = highest(faults.map(faultStatus));
    if (s) floorStatus.set(floor, s);
  }
  const buildingStatus = new Map<string, Status>();
  for (const [floor, s] of floorStatus) {
    const b = floorBuilding.get(floor);
    if (!b) continue;
    const prev = buildingStatus.get(b);
    buildingStatus.set(b, prev ? (highest([prev, s]) ?? s) : s);
  }
  return { asOf, openFaults, zoneStatus, floorStatus, buildingStatus, floorFaults };
}

// ---------------------------------------------------------------- impact

/** 1 refrigeration ton = 3.51685 kW (a unit definition, not an assumption). */
const KW_PER_TR = 3.51685;

export interface Assumptions {
  plantKwPerTr: number;
  tariff: number;
  grid: number;
  text: string;
}

export function assumptionsOf(data: CampusData): Assumptions {
  const o = data.interventions.find((i) => i.outcome)?.outcome;
  return {
    plantKwPerTr: o?.plant_kw_per_tr ?? 0.9,
    tariff: o?.tariff_qar_per_kwh ?? 0.13,
    grid: o?.grid_kgco2_per_kwh ?? 0.4606,
    text: o?.impact_assumptions ?? "",
  };
}

export interface Impact {
  kwhTh: number;
  kwhElec: number;
  qar: number;
  tco2: number;
}

export function impactOf(kwhTh: number, a: Assumptions): Impact {
  const kwhElec = (kwhTh / KW_PER_TR) * a.plantKwPerTr;
  return { kwhTh, kwhElec, qar: kwhElec * a.tariff, tco2: (kwhElec * a.grid) / 1000 };
}

// ---------------------------------------------------------------- findings

export type Saving =
  | { kind: "estimate"; kwh: number; low: number; high: number; per: "year"; note: string }
  | { kind: "measured"; kwh: number; days: number; note: string }
  | { kind: "zero"; note: string }
  | { kind: "verified"; outcome: Outcome };

export interface Finding {
  id: string;
  title: string;
  status: Status;
  /** "dismissed": a sample of a finding someone dismissed for now (Today); it is not in Needs you until reopened. */
  group: "needs-you" | "earlier" | "saved" | "dismissed";
  building: string;
  floors: string[];
  zones: string[];
  equipment: string[];
  saving: Saving;
  /** "Below target while empty": too-cold alarms in zones nobody uses are a symptom of the waste, not a fault. */
  comfort: { kind: "cold-empty" | "none"; word: string; zones: string[] };
  judgment: Judgment;
  runs: QueryRun[];
  faults: Fault[];
  intervention: Intervention | null;
  firstSeen: Date | null;
  occurrence: { days: { day: string; on: boolean }[]; caption: string };
}

/**
 * Titles are written for the screens: the agent wrote claims, not titles. Each title restates the
 * claim's first sentence in the building's words. Everything else is data.
 */
export const CURATED: { id: string; title: string; group: Finding["group"]; intervention?: string }[] = [
  { id: "J-3b8f8a29288e", title: "Lecture Hall cools empty rooms on break days", group: "needs-you", intervention: "I2" },
  // This is the verified classroom standby fix (I1, same two room groups) slipping, so the title says so.
  // One state, "slipping", and the fix named in words ("standby" alone was jargon).
  { id: "J-e8ced5148a09", title: "Empty classrooms are no longer held at 26\u00a0°C", group: "needs-you" },
  { id: "J-32793b7bbe65", title: "Engineering cools empty first-floor rooms over the break", group: "needs-you" },
  { id: "J-8eacf1ddd190", title: "Library's second-floor unit could not cool on summer mornings", group: "earlier" },
  { id: "J-7fb544a7b909", title: "Administration's cooling station ran with a low temperature difference", group: "earlier" },
  { id: "J-bbb76a3cc5d3", title: "Teaching-lab unit cooled empty labs on weekends", group: "earlier" },
  { id: "J-7f84b3687828", title: "Empty classrooms held at 26\u00a0°C", group: "saved", intervention: "I1" },
  { id: "J-404ae152748c", title: "Air unit 2 may send air colder than the Lecture Hall rooms need", group: "dismissed" },
];

const DAY = 86_400_000;

function localDay(d: Date): string {
  // Qatar is UTC+3 all year; the twin's days are local days.
  return new Date(d.getTime() + 3 * 3_600_000).toISOString().slice(0, 10);
}

function breakDayExtra(daily: DayRow[], meter: string, since: string, until: string) {
  const days = daily.filter((d) => d.meter === meter && d.day >= since && d.day <= until);
  const closed = days.filter((d) => d.day_type === "closed" || d.day_type === "saturday");
  const closedMean = closed.reduce((s, d) => s + d.kwh, 0) / Math.max(1, closed.length);
  const breaks = days.filter((d) => d.day_type === "break");
  const extra = breaks.reduce((s, d) => s + d.kwh - closedMean, 0);
  return { extra, breakDays: breaks.length, closedMean, days };
}

export function findingsAt(data: CampusData, twin: Twin, facts: Facts): Finding[] {
  const byId = new Map(data.judgments.map((j) => [j.id, j]));
  const faultById = new Map(data.faults.map((f) => [f.id, f]));
  const zoneById = new Map(data.campus.zones.map((z) => [z.id, z]));
  const out: Finding[] = [];
  for (const c of CURATED) {
    const j = byId.get(c.id);
    if (!j) continue;
    const faultIds = j.about.filter((a) => a.kind === "Fault").map((a) => a.id);
    const faults = faultIds.map((id) => faultById.get(id)).filter((f): f is Fault => Boolean(f));
    const zones = j.about.filter((a) => a.kind === "Zone").map((a) => a.id);
    const equipment = j.about.filter((a) => ["AHU", "ETS", "VAV", "FCU", "Meter"].includes(a.kind)).map((a) => a.id);
    const floors = [...new Set(zones.map((z) => zoneById.get(z)?.floor).filter((f): f is string => Boolean(f)))];
    const building = j.about.find((a) => a.kind === "Building")?.id ?? buildingOf(data, zones[0] ?? equipment[0] ?? "")?.id ?? "";
    const interventionId = c.intervention ?? j.recommends[0];
    const intervention = data.interventions.find((i) => i.id === interventionId) ?? null;
    const runs = j.runs.map((r) => data.evidence.runs[r.id]).filter((r): r is QueryRun => Boolean(r));
    const tooCold = faults.filter((f) => f.rule_id === "zone_too_cold").map((f) => f.equipment);
    const comfort: Finding["comfort"] = tooCold.length
      ? { kind: "cold-empty", word: `${String(tooCold.length)} room ${tooCold.length === 1 ? "group" : "groups"} below target while empty`, zones: tooCold }
      : { kind: "none", word: "No comfort effect found", zones: [] };
    const statuses = faults.filter((f) => f.rule_id !== "zone_too_cold").map(faultStatus);
    let status: Status = highest(statuses.filter((s) => s === "waste")) ?? highest(statuses) ?? "fault";
    if (c.group === "saved") status = "ok";
    // Its only alarms are below-target ones, a symptom: the finding is about cooling more than needed, so it reads as waste.
    if (c.group === "dismissed" && !statuses.length) status = "waste";

    let saving: Saving;
    if (c.group === "saved" && intervention?.outcome) {
      saving = { kind: "verified", outcome: intervention.outcome };
    } else if (j.estimated_kwh && j.estimated_kwh > 0) {
      saving = {
        kind: "estimate",
        kwh: j.estimated_kwh,
        low: j.estimated_kwh_low ?? j.estimated_kwh,
        high: j.estimated_kwh_high ?? j.estimated_kwh,
        per: "year",
        note: j.saving_note ?? "",
      };
    } else if (c.id === "J-3b8f8a29288e") {
      saving = {
        kind: "measured",
        kwh: facts.lh.extra.value,
        days: facts.lh.days.value,
        note: `Break days used ${facts.lh.extra.text}\u00a0kWh of cooling more than a normal closed day (${facts.lh.closedDay.text}\u00a0kWh). Barid can only predict savings for rooms that are empty all year.`,
      };
    } else {
      saving = { kind: "zero", note: j.saving_note ?? "Barid has no estimator for this kind of fault yet." };
    }

    const firstSeen = faults.length ? new Date(Math.min(...faults.map((f) => parseTime(f.first_seen).getTime()))) : null;
    const days: { day: string; on: boolean }[] = [];
    let caption = "Days the fault was active, last 14 days";
    if (c.id === "J-3b8f8a29288e") {
      // Full days only, ending yesterday, so the count matches "8 break days" everywhere (today is still running).
      const m = breakDayExtra(data.daily, "LH-M-CHW", localDay(new Date(twin.asOf.getTime() - 14 * DAY)), localDay(new Date(twin.asOf.getTime() - DAY)));
      for (const d of m.days) days.push({ day: d.day, on: d.day_type === "break" && d.kwh > m.closedMean });
      const fmt = (d: string | undefined) =>
        d ? dateFormat({ day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(`${d}T00:00:00Z`)) : "";
      caption = `Break days with cooling above a normal closed day, ${fmt(m.days[0]?.day)} to ${fmt(m.days[m.days.length - 1]?.day)}`;
    } else {
      for (let i = 13; i >= 0; i--) {
        const day = localDay(new Date(twin.asOf.getTime() - i * DAY));
        const on = faults.some((f) => localDay(parseTime(f.first_seen)) <= day && localDay(parseTime(f.resolved_at ?? f.last_seen)) >= day);
        days.push({ day, on });
      }
    }
    out.push({
      id: j.id,
      title: c.title,
      status,
      group: c.group,
      building,
      floors,
      zones,
      equipment,
      saving,
      comfort,
      judgment: j,
      runs,
      faults,
      intervention,
      firstSeen,
      occurrence: { days, caption },
    });
  }
  return out;
}

/** Every campus id starts with its building code (LH-L1-Z1, LIB-AHU-2), except ETS-<code>. */
export function buildingOf(data: { campus: Pick<Campus, "buildings"> }, id: string) {
  const parts = id.split("-");
  const code = parts[0] === "ETS" ? parts[1] : parts[0];
  return data.campus.buildings.find((b) => b.code === code);
}

export function confidenceWord(c: number): "High" | "Medium" | "Low" {
  return c >= 0.75 ? "High" : c >= 0.6 ? "Medium" : "Low";
}

/** Confidence as the word a facility manager reads on Review. */
export function confidenceLabel(c: number): string {
  const w = confidenceWord(c);
  return w === "High" ? "Sure" : w === "Medium" ? "Fairly sure" : "Not sure: check on site";
}

/** Confidence as a plain sentence a facility manager can act on; the percentage stays in the agent tab. */
export function confidenceText(c: number): string {
  const w = confidenceWord(c);
  return w === "High" ? "The agent is sure" : w === "Medium" ? "The agent is fairly sure" : "The agent is not sure: check on site";
}

/**
 * The model's colours come from findings with a card, never from raw alarms:
 * a zone has a status only if an open "needs you" finding covers it.
 */
export function findingTwin(raw: Twin, findings: Finding[], data: CampusData): Twin {
  const zoneFloor = new Map(data.campus.zones.map((z) => [z.id, z.floor]));
  const floorBuilding = new Map(data.campus.floors.map((f) => [f.id, f.building]));
  const zoneStatus = new Map<string, Status>();
  const floorFaults = new Map<string, Fault[]>();
  for (const f of findings.filter((x) => x.group === "needs-you")) {
    for (const z of f.zones) zoneStatus.set(z, highest([f.status, zoneStatus.get(z) ?? null]) ?? f.status);
  }
  const floorStatus = new Map<string, Status>();
  for (const [z, s] of zoneStatus) {
    const fl = zoneFloor.get(z);
    if (fl) floorStatus.set(fl, highest([s, floorStatus.get(fl) ?? null]) ?? s);
  }
  for (const [fl, list] of raw.floorFaults) if (floorStatus.has(fl)) floorFaults.set(fl, list);
  const buildingStatus = new Map<string, Status>();
  for (const [fl, s] of floorStatus) {
    const b = floorBuilding.get(fl);
    if (b) buildingStatus.set(b, highest([s, buildingStatus.get(b) ?? null]) ?? s);
  }
  return { asOf: raw.asOf, openFaults: raw.openFaults, zoneStatus, floorStatus, buildingStatus, floorFaults };
}
