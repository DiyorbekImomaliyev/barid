import { reachedOf, runOnCopy, usePromise, type Reached } from "@/data/fields/ask-graph";
import { SITE } from "@/data/fields/bundle";
import type { Read } from "@/data/fields/today";
import type { Campus } from "@/data/types";
import type { RunResult } from "@/relate/types";

/**
 * The campus's parts by kind, from the store's rows (`web_explore_campus`), and what one of them reaches. The diagram
 * draws each part beside the part that feeds it (plant -> cooling station -> air unit or a room group's own fan coil
 * -> room group -> rooms; units follow timetables, with dates); what a part serves and what serves it is walked on
 * the visitor's copy by `agent_affected`, never here.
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

/** The most nodes one walk returns; the campus's plant reaches 163. */
const REACH_LIMIT = 500;

/** What `agent_affected` found from one node on one local day: the run behind it, what serves it and what it feeds. */
export interface Reach {
  id: string;
  run: RunResult;
  params: { id: string; since: string; until: string; limit: number };
  /** Every node the walk reached, the start included. */
  all: ReadonlySet<string>;
  /** Upstream: what serves it, up to the plant. */
  up: readonly Reached[];
  /** Downstream, by kind: stations, units (air units and fan coils), room groups and rooms. */
  ets: readonly string[];
  units: readonly string[];
  zones: readonly string[];
  rooms: readonly string[];
  /** Downstream one hop away: what it feeds directly. */
  next: readonly Reached[];
}

const LABELS = { ets: ["ETS"], units: ["AHU", "FCU", "MAU"], zones: ["Zone"], rooms: ["Room", "GuestRoom"] } as const;

export function reachFrom(id: string, run: RunResult, params: Reach["params"]): Reach {
  const rows = reachedOf(run);
  const down = rows.filter((r) => r.direction === "downstream");
  const of = (labels: readonly string[]) => down.filter((r) => labels.includes(r.label)).map((r) => r.id);
  return {
    id,
    run,
    params,
    all: new Set(rows.map((r) => r.id)),
    up: rows.filter((r) => r.direction === "upstream"),
    ets: of(LABELS.ets),
    units: of(LABELS.units),
    zones: of(LABELS.zones),
    rooms: of(LABELS.rooms),
    next: down.filter((r) => r.depth === 1),
  };
}

const walks = new Map<string, Promise<Reach>>();

/** One walk per node and day on a site's copy, shared by the diagram, its heading and the panel. */
function reachOf(site: string, id: string, day: string): Promise<Reach> {
  const key = `${site}|${id}|${day}`;
  let walk = walks.get(key);
  if (!walk) {
    const params = { id, since: day, until: day, limit: REACH_LIMIT };
    walk = runOnCopy(site, "agent_affected", params).then((run) => reachFrom(id, run, params));
    walk.catch(() => walks.delete(key));
    walks.set(key, walk);
  }
  return walk;
}

/** What `id` serves and what serves it on the local day `day` (a timetable reaches the units that follow it that day). */
export function useReach(id: string | null, day: string, site: string = SITE): Read<Reach> {
  return usePromise(id ? `${site}|${id}|${day}` : null, id ? () => reachOf(site, id, day) : null);
}

const plural = (n: number, one: string, many: string) => `${String(n)} ${n === 1 ? one : many}`;

/** "Affects 1 unit, 4 room groups and 12 rooms · 2 open findings": what the walk reached, and the findings there. */
export function affectsLine(kind: NodeKind | null, reach: Reach, findings: readonly { zones: readonly string[] }[]): string {
  const parts: string[] = [];
  if (kind === "plant") parts.push(plural(reach.ets.length, "cooling station", "cooling stations"));
  if (kind === "plant" || kind === "ets" || kind === "schedule") parts.push(plural(reach.units.length, "unit", "units"));
  if (kind !== "zone" && kind !== "room") parts.push(plural(reach.zones.length, "room group", "room groups"));
  if (kind !== "room") parts.push(plural(reach.rooms.length, "room", "rooms"));
  const zones = new Set(kind === "zone" ? [reach.id, ...reach.zones] : reach.zones);
  const open = findings.filter((f) => f.zones.some((z) => zones.has(z))).length;
  const list = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts.at(-1) ?? ""}` : (parts[0] ?? "");
  return `Affects ${list}${open ? ` · ${plural(open, "open finding", "open findings")}` : ""}`;
}
