import type { Campus, Fault } from "@/data/types";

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

/** Every campus id starts with its building code (LH-L1-Z1, LIB-AHU-2), except ETS-<code>. */
export function buildingOf(data: { campus: Pick<Campus, "buildings"> }, id: string) {
  const parts = id.split("-");
  const code = parts[0] === "ETS" ? parts[1] : parts[0];
  return data.campus.buildings.find((b) => b.code === code);
}
