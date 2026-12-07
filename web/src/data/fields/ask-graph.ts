import { useEffect, useState } from "react";

import { stableStringify } from "@/data/cache";
import { openYourCopy, readCopy, useYourCopy } from "@/data/commands";
import { bundleFile } from "@/data/fields/bundle";
import { perCooling } from "@/data/fields/cooling";
import type { Read } from "@/data/fields/today";
import { hitOf, searchParams, type SearchHit, type SearchKind } from "@/lib/search";
import type { QueryId, QueryParams } from "@/relate/catalogue";
import type { RunResult } from "@/relate/types";

/**
 * What Ask Barid reads from the visitor's copy of a site's graph without a model: search (`agent_search`), the graph
 * around one node (`agent_affected`) and the days whose load shape is most alike (`agent_similar_days`, drawn with
 * `web_day_shapes`). The shaping is pure and tested; the hooks run the catalogue queries on the copy.
 */

const text = (v: unknown): string | null => (typeof v === "string" ? v : null);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const texts = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);

// --- What's affected ------------------------------------------------------------------------------------------------

export type Direction = "start" | "upstream" | "downstream";

export interface Reached {
  direction: Direction;
  id: string;
  label: string;
  name: string | null;
  depth: number;
  via: string | null;
  classes: readonly string[];
  bookings: readonly string[];
  stays: readonly string[];
}

/** One distance from the start on one side: how many of each kind, and the few names worth reading. */
export interface Ring {
  direction: Exclude<Direction, "start">;
  depth: number;
  count: number;
  kinds: readonly { label: string; count: number }[];
  /** At most three: those people use first, then those with a name, then equipment before rooms. */
  names: readonly Reached[];
  people: People;
}

export interface People {
  classes: number;
  bookings: number;
  stays: number;
}

export interface Affected {
  start: Reached | null;
  upstream: readonly Ring[];
  downstream: readonly Ring[];
  /** Nodes the walk reached, the start included, and how many of them the rows hold. */
  reached: number;
  shown: number;
  /** Everyone in the rooms downstream in the window: distinct classes, bookings and stays. */
  people: People;
}

const DIRECTIONS = new Set<string>(["start", "upstream", "downstream"]);

export function reachedOf({ rows }: Pick<RunResult, "rows">): Reached[] {
  return rows.flatMap((r): Reached[] => {
    const direction = text(r.direction);
    const id = text(r.id);
    if (!direction || !DIRECTIONS.has(direction) || !id) return [];
    return [
      {
        direction: direction as Direction,
        id,
        label: text(r.label) ?? "",
        name: text(r.name),
        depth: num(r.depth) ?? 0,
        via: text(r.via),
        classes: texts(r.classes),
        bookings: texts(r.bookings),
        stays: texts(r.stays),
      },
    ];
  });
}

/** Equipment reads before the spaces it serves; the plant first. */
const WEIGHT: Readonly<Record<string, number>> = {
  CoolingPlant: 0,
  ThermalStorage: 1,
  ETS: 2,
  Collection: 3,
  AHU: 4,
  MAU: 4,
  FCU: 5,
  VAV: 5,
  Building: 6,
  Zone: 7,
  Room: 8,
  GuestRoom: 8,
};
const weight = (label: string) => WEIGHT[label] ?? 9;
const used = (r: Reached) => r.classes.length + r.bookings.length + r.stays.length;
const named = (r: Reached) => (r.name ? 1 : 0);

function peopleOf(rows: readonly Reached[]): People {
  const classes = new Set<string>();
  const bookings = new Set<string>();
  const stays = new Set<string>();
  for (const r of rows) {
    r.classes.forEach((c) => classes.add(c));
    r.bookings.forEach((b) => bookings.add(b));
    r.stays.forEach((s) => stays.add(s));
  }
  return { classes: classes.size, bookings: bookings.size, stays: stays.size };
}

function ringsOf(rows: readonly Reached[], direction: Ring["direction"]): Ring[] {
  const byDepth = new Map<number, Reached[]>();
  for (const r of rows) if (r.direction === direction) byDepth.set(r.depth, [...(byDepth.get(r.depth) ?? []), r]);
  return [...byDepth.entries()]
    .sort(([a], [b]) => a - b)
    .map(([depth, ring]) => {
      const kinds = new Map<string, number>();
      for (const r of ring) kinds.set(r.label, (kinds.get(r.label) ?? 0) + 1);
      const names = [...ring]
        .sort((a, b) => used(b) - used(a) || named(b) - named(a) || weight(a.label) - weight(b.label) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
        .slice(0, 3);
      return {
        direction,
        depth,
        count: ring.length,
        kinds: [...kinds.entries()].sort(([a], [b]) => weight(a) - weight(b) || a.localeCompare(b)).map(([label, count]) => ({ label, count })),
        names,
        people: peopleOf(ring),
      };
    });
}

/** `agent_affected`'s rows by side and distance, as the panel shows them. */
export function affectedOf(rows: readonly Reached[], reached: number): Affected {
  return {
    start: rows.find((r) => r.direction === "start") ?? null,
    upstream: ringsOf(rows, "upstream"),
    downstream: ringsOf(rows, "downstream"),
    reached,
    shown: rows.length,
    people: peopleOf(rows.filter((r) => r.direction === "downstream")),
  };
}

const WORDS: Readonly<Record<string, [string, string]>> = {
  CoolingPlant: ["cooling plant", "cooling plants"],
  ThermalStorage: ["storage tank", "storage tanks"],
  ETS: ["cooling station", "cooling stations"],
  Collection: ["riser", "risers"],
  AHU: ["air unit", "air units"],
  MAU: ["fresh-air unit", "fresh-air units"],
  FCU: ["fan coil", "fan coils"],
  VAV: ["air box", "air boxes"],
  Building: ["building", "buildings"],
  Zone: ["room group", "room groups"],
  Room: ["room", "rooms"],
  GuestRoom: ["guest room", "guest rooms"],
};

/** "2 air units", "1 room group": a count of a kind in the panel's words. */
export function kindWords(label: string, count: number): string {
  const [one, many] = WORDS[label] ?? [label, label];
  return `${String(count)} ${count === 1 ? one : many}`;
}

/** The kind of a search entry in a word or two: "Air unit", "Guest room", "Finding". */
export function kindLabel(kind: string, label: string): string {
  const word = kind === "equipment" || label === "GuestRoom" ? kindWords(label, 1).slice(2) : kind;
  return word.charAt(0).toUpperCase() + word.slice(1);
}

// --- Days like this ---------------------------------------------------------------------------------------------

export interface SimilarDay {
  /** The DayProfile id, `<meter>:<YYYY-MM-DD>`. */
  id: string;
  meter: string;
  date: string;
  dow: number | null;
  dayType: string | null;
  kwh: number | null;
  /** Cosine similarity of the hourly shapes, in [0, 1]; the distance is what is left to 1. */
  score: number;
  distance: number;
  building: string | null;
  /** The share of the day's energy in each hour (24 values), or null when the copy has no shape for it. */
  shape: readonly number[] | null;
  /** The day searched from: the query returns it first. */
  self: boolean;
}

/** `agent_similar_days`'s rows of the meter searched from, joined to their shapes (`web_day_shapes`), nearest first. */
export function similarDaysOf(similar: Pick<RunResult, "rows">, shapes: Pick<RunResult, "rows">, from: string): SimilarDay[] {
  const byDay = new Map(shapes.rows.map((r) => [text(r.day) ?? "", r]));
  const meterOf = (id: string, date: string) => id.slice(0, Math.max(0, id.length - date.length - 1));
  return similar.rows.flatMap((r): SimilarDay[] => {
    const id = text(r.day);
    const date = text(r.date);
    const score = num(r.score);
    if (!id || !date || score === null || !from.startsWith(`${meterOf(id, date)}:`)) return [];
    const shape = byDay.get(id);
    const values = Array.isArray(shape?.shape) ? shape.shape.filter((x): x is number => typeof x === "number") : null;
    return [
      {
        id,
        meter: meterOf(id, date),
        date,
        dow: num(r.dow),
        dayType: text(r.day_type),
        kwh: num(r.kwh),
        score,
        distance: Math.max(0, Math.round((1 - score) * 10_000) / 10_000),
        building: text(shape?.building),
        shape: values?.length === 24 ? values : null,
        self: id === from,
      },
    ];
  });
}

export interface MeterDays {
  id: string;
  kind: string | null;
  targets: readonly string[];
  /** Each day's total, oldest first. */
  days: readonly (readonly [string, number])[];
}

/** The chilled-water meters of `series.json`, with their daily totals. */
export function metersOf(json: unknown): MeterDays[] {
  const meters = (json as { meters?: unknown } | null)?.meters;
  if (!Array.isArray(meters)) throw new Error("series.json has no meters");
  return meters.flatMap((m: unknown): MeterDays[] => {
    const v = m as Record<string, unknown> | null;
    const id = text(v?.id);
    if (!v || !id || v.kind !== "chilledwater") return [];
    const days = Array.isArray(v.days)
      ? v.days.flatMap((d: unknown): [string, number][] => {
          const [day, kwh] = Array.isArray(d) ? (d as unknown[]) : [];
          return typeof day === "string" && typeof kwh === "number" ? [[day, kwh]] : [];
        })
      : [];
    return [{ id, kind: text(v.kind), targets: texts(v.targets), days }];
  });
}

/**
 * The chilled-water meter that measures a node: the first of the walk (the node, then what serves it nearest first,
 * then what it feeds) that one meter targets alone, or that a meter is named after.
 */
export function meterFor(walk: readonly Pick<Reached, "id" | "direction" | "depth">[], meters: readonly MeterDays[]): MeterDays | null {
  const order = [...walk].sort((a, b) => side(a.direction) - side(b.direction) || a.depth - b.depth);
  for (const node of order) {
    const named = meters.find((m) => m.id === `${node.id}-M-CHW`);
    if (named) return named;
    const targeting = meters.filter((m) => m.targets.includes(node.id));
    if (targeting.length === 1) return targeting[0] ?? null;
  }
  return null;
}

const side = (d: Direction) => (d === "start" ? 0 : d === "upstream" ? 1 : 2);

/**
 * The day to search from: `preferred` (a finding's last day) if the copy holds its profile and the meter ran that day,
 * else the latest such day. The copy holds each meter's last `kept` days.
 */
export function dayFor(meter: MeterDays, preferred: string | null, kept: number): string | null {
  const recent = meter.days.slice(-kept);
  const ran = recent.filter(([, kwh]) => kwh > 0);
  if (preferred && ran.some(([day]) => day === preferred)) return preferred;
  return (ran.at(-1) ?? recent.at(-1))?.[0] ?? null;
}

// --- Reading the copy -------------------------------------------------------------------------------------------

const asError = (error: unknown) => (error instanceof Error ? error : new Error(String(error)));

/** A search of a site's copy: its hits, the run (rows, the engine's time, digest) and the parameters it ran with. */
export interface Searched {
  site: string;
  hits: SearchHit[];
  run: RunResult;
  params: ReturnType<typeof searchParams>;
}

/**
 * The best `limit` hits for `query`, searched and ranked by Relate on the site's copy (`agent_search`), of the given
 * kinds (all when null): the search box's search, and a recorded search step run again. The copy holds its search
 * entries only after the first screen, and a search before then waits for them.
 */
export function searchCopy(site: string, query: string, limit: number, kinds: readonly SearchKind[] | null = null): Promise<Searched> {
  const params = searchParams(query, kinds, limit);
  return openYourCopy(site)
    .then((copy) => copy.searchReady().then(() => copy.run("agent_search", params)))
    .then((run) => ({ site, hits: run.rows.map(hitOf), run, params }));
}

/**
 * The search of `query` on a site's copy, run again as the words change (one statement per keystroke). `latest` is
 * the last search that finished, so the hits shown stay until the next ones arrive; `preparing` is true until the
 * copy holds its search entries.
 */
export function useSearch(site: string, query: string, limit: number): { read: Read<Searched>; latest: Searched | null; preparing: boolean } {
  const preparing = useYourCopy(site).search !== "ready";
  const key = `${site}|${String(limit)}|${query}`;
  const [state, setState] = useState<{ key: string; read: Read<Searched>; latest: Searched | null }>({ key, read: { phase: "loading" }, latest: null });
  useEffect(() => {
    let live = true;
    searchCopy(site, query, limit).then(
      (value) => {
        if (live) setState({ key, read: { phase: "ready", value }, latest: value });
      },
      (error: unknown) => {
        if (live) setState((last) => ({ key, read: { phase: "error", error: asError(error) }, latest: last.latest }));
      },
    );
    return () => {
      live = false;
    };
  }, [key, site, query, limit]);
  return { read: state.key === key ? state.read : { phase: "loading" }, latest: state.latest?.site === site ? state.latest : null, preparing };
}

/** A promise as a read, again whenever `key` changes; null `start` stays loading. */
export function usePromise<T>(key: string | null, start: (() => Promise<T>) | null): Read<T> {
  const [state, setState] = useState<{ key: string | null; read: Read<T> }>({ key, read: { phase: "loading" } });
  useEffect(() => {
    if (key === null || !start) return;
    let live = true;
    start().then(
      (value) => {
        if (live) setState({ key, read: { phase: "ready", value } });
      },
      (error: unknown) => {
        if (live) setState({ key, read: { phase: "error", error: asError(error) } });
      },
    );
    return () => {
      live = false;
    };
    // `start` is a fresh closure every render; `key` names what it reads.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return state.key === key ? state.read : { phase: "loading" };
}

/** Run one catalogue query on a site's copy. */
export function runOnCopy<Id extends QueryId>(site: string, id: Id, params: QueryParams<Id>): Promise<RunResult> {
  return readCopy(site).then((copy) => copy.run(id, params));
}

const once = new Map<string, Promise<unknown>>();

function cached<T>(key: string, start: () => Promise<T>): Promise<T> {
  let pending = once.get(key) as Promise<T> | undefined;
  if (!pending) {
    pending = start();
    pending.catch(() => once.delete(key));
    once.set(key, pending);
  }
  return pending;
}

/** The last day of data the copy holds (YYYY-MM-DD), read once per site. */
export function copyLastDay(site: string): Promise<string | null> {
  return cached(`horizon:${site}`, () => runOnCopy(site, "agent_store_horizon", {}).then(({ rows }) => text(rows[0]?.last_day)));
}


/** The chilled-water meters of a site with their daily totals. */
export function siteMeters(site: string): Promise<MeterDays[]> {
  return cached(`meters:${site}`, () => bundleFile("series.json", site).then(metersOf));
}

/** The DayProfiles a bundle keeps per meter (its manifest's subset). */
export function keptDays(site: string): Promise<number> {
  return cached(`kept:${site}`, () =>
    bundleFile("manifest.json", site).then((m) => num((m as { subset?: { day_profiles?: { days_per_meter?: unknown } } }).subset?.day_profiles?.days_per_meter) ?? 0),
  );
}

/** A week to the copy's last day: the window "who uses it" is counted in. */
export function weekTo(last: string): { since: string; until: string } {
  const end = new Date(`${last}T00:00:00Z`);
  const start = new Date(end.getTime() - 6 * 86_400_000);
  return { since: start.toISOString().slice(0, 10), until: last };
}

export interface AffectedRead {
  affected: Affected;
  rows: readonly Reached[];
  run: RunResult;
  window: { since: string; until: string };
}

export const AFFECTED_LIMIT = 200;

/** The graph around `id` on a site's copy, with who uses the rooms in the copy's last week. */
export function useAffected(site: string, id: string | null): Read<AffectedRead> {
  return usePromise(id ? `${site}|${id}` : null, () =>
    copyLastDay(site).then(async (last) => {
      const window = weekTo(last ?? new Date().toISOString().slice(0, 10));
      const run = await runOnCopy(site, "agent_affected", { id: id ?? "", ...window, limit: AFFECTED_LIMIT });
      const rows = reachedOf(run);
      return { affected: affectedOf(rows, num(run.rows[0]?.reached) ?? rows.length), rows, run, window };
    }),
  );
}

export interface DaysRead {
  meter: MeterDays;
  day: string;
  days: SimilarDay[];
  /** How many recent days of each meter the copy keeps. */
  kept: number;
  /** Plant electricity per kWh of cooling, from the site's manifest: a day's cooling shown as Charts shows it. */
  perCooling: number | null;
  runs: { similar: RunResult; shapes: RunResult };
}

/** The day searched from and the six nearest of the same meter. */
export const SIMILAR_DAYS = 7;
/**
 * How many days the search returns before they are narrowed to the meter: it ranks every meter of the building, and
 * the same day on the building's own meter is often nearest a unit's.
 */
export const SEARCHED_DAYS = 50;

/**
 * The days whose shape is most like the day of the meter that measures `walk`'s node: `preferred` if the copy holds
 * it, else the meter's latest day that ran. Null when nothing in the walk is metered.
 */
export function useSimilarDays(site: string, walk: readonly Reached[] | null, preferred: string | null): Read<DaysRead | null> {
  const key = walk ? `${site}|${stableStringify(walk.map((r) => r.id))}|${preferred ?? ""}` : null;
  return usePromise(key, async () => {
    const [meters, kept, factor] = await Promise.all([siteMeters(site), keptDays(site), perCooling(site)]);
    const meter = meterFor(walk ?? [], meters);
    const day = meter ? dayFor(meter, preferred, kept) : null;
    if (!meter || !day) return null;
    const from = `${meter.id}:${day}`;
    const similar = await runOnCopy(site, "agent_similar_days", { day: from, k: SEARCHED_DAYS });
    const ids = similar.rows.map((r) => text(r.day)).filter((x): x is string => x?.startsWith(`${meter.id}:`) === true);
    const shapes = await runOnCopy(site, "web_day_shapes", { days: ids.slice(0, SIMILAR_DAYS) });
    return { meter, day, days: similarDaysOf(similar, shapes, from).slice(0, SIMILAR_DAYS), kept, perCooling: factor, runs: { similar, shapes } };
  });
}
