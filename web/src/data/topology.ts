import type { CampusState } from "@/data/campus";
import { localDay } from "@/data/time";
import type { Campus } from "@/data/types";

/**
 * What feeds what, from the store's rows only. Plant -> cooling station (ETS) -> air unit (AHU) or a
 * room group's own fan coil -> room group -> rooms. Timetables are followed by units, with dates (`follows`).
 */
export type NodeKind = "plant" | "ets" | "ahu" | "fcu" | "zone" | "room" | "schedule";

export function kindOf(c: Campus, id: string): NodeKind | null {
  if (id === c.plant.id) return "plant";
  if (c.ets.some((e) => e.id === id)) return "ets";
  if (c.ahus.some((a) => a.id === id)) return "ahu";
  if (c.zones.some((z) => z.terminal === id && !z.ahu)) return "fcu";
  if (c.zones.some((z) => z.id === id)) return "zone";
  if (c.rooms.some((r) => r.id === id)) return "room";
  if (c.schedules.some((s) => s.id === id)) return "schedule";
  return null;
}

/** The unit that cools a room group: its air unit, or its own fan coil. */
export const unitOf = (c: Campus, zoneId: string): string | null => {
  const z = c.zones.find((x) => x.id === zoneId);
  return z ? (z.ahu ?? z.terminal) : null;
};

/** The station a unit hangs off. */
export const etsOf = (c: Campus, unit: string): string | null =>
  c.ahus.find((a) => a.id === unit)?.ets ?? c.zones.find((z) => z.terminal === unit && !z.ahu)?.ets ?? null;

/** The timetable a unit follows on a local day (YYYY-MM-DD). */
export function scheduleOf(c: Campus, unit: string, day: string): string | null {
  return c.follows.find((f) => f.unit === unit && (!f.from || f.from <= day) && (!f.until || f.until >= day))?.schedule ?? null;
}

export interface Reach {
  ets: string[];
  units: string[];
  zones: string[];
  rooms: string[];
}

/** Everything downstream of a node: what it affects. */
export function affectedBy(c: Campus, id: string, day: string): Reach {
  const kind = kindOf(c, id);
  let ets: string[] = [];
  let units: string[] = [];
  if (kind === "plant") ets = c.ets.map((e) => e.id);
  else if (kind === "ets") ets = [id];
  if (kind === "plant" || kind === "ets") {
    units = [
      ...c.ahus.filter((a) => ets.includes(a.ets ?? "")).map((a) => a.id),
      ...c.zones.filter((z) => !z.ahu && z.terminal && ets.includes(z.ets ?? "")).map((z) => z.terminal ?? ""),
    ];
  } else if (kind === "ahu" || kind === "fcu") units = [id];
  else if (kind === "schedule") units = [...new Set(c.follows.filter((f) => f.schedule === id).map((f) => f.unit))].filter((u) => scheduleOf(c, u, day) === id);
  const zones =
    kind === "zone"
      ? [id]
      : kind === "room"
        ? []
        : c.zones.filter((z) => units.includes(z.ahu ?? "") || (!z.ahu && units.includes(z.terminal ?? ""))).map((z) => z.id);
  const rooms = kind === "room" ? [id] : c.rooms.filter((r) => zones.includes(r.zone)).map((r) => r.id);
  return { ets, units, zones, rooms };
}

/** Everything upstream of a node: its supply path back to the plant. */
export function supplyOf(c: Campus, id: string): string[] {
  const kind = kindOf(c, id);
  const zone = kind === "room" ? (c.rooms.find((r) => r.id === id)?.zone ?? null) : kind === "zone" ? id : null;
  const unit = zone ? unitOf(c, zone) : kind === "ahu" || kind === "fcu" ? id : null;
  const ets = unit ? etsOf(c, unit) : kind === "ets" ? id : null;
  return [zone, unit, ets, kind === "schedule" ? null : c.plant.id].filter((x): x is string => Boolean(x));
}

/** The one line over the graph: what the selection affects, counted from the store. */
export function affectsLine(cs: CampusState, id: string, t: number): string {
  const c = cs.data.campus;
  const day = localDay(t - 1);
  const r = affectedBy(c, id, day);
  const kind = kindOf(c, id);
  const parts: string[] = [];
  if (kind === "plant") parts.push(`${String(r.ets.length)} cooling stations`);
  if (kind === "plant" || kind === "ets" || kind === "schedule") parts.push(`${String(r.units.length)} ${r.units.length === 1 ? "unit" : "units"}`);
  if (kind !== "zone" && kind !== "room") parts.push(`${String(r.zones.length)} room ${r.zones.length === 1 ? "group" : "groups"}`);
  if (kind !== "room") parts.push(`${String(r.rooms.length)} ${r.rooms.length === 1 ? "room" : "rooms"}`);
  const open = cs.needs.filter((f) => f.zones.some((z) => r.zones.includes(z))).length;
  const list = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1] ?? ""}` : (parts[0] ?? "");
  return `Affects ${list}${open ? ` · ${String(open)} open ${open === 1 ? "finding" : "findings"}` : ""}`;
}
