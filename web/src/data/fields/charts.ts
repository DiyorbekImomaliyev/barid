import { useEffect, useMemo, useState } from "react";

import { chartLanes, compareChoices, daily, dailySpan, hasHourly, hourlyWindow, measuresFor, spanWords, zonesWithReadings, type Data, type Measure, type Range } from "@/components/lanes/chart-set";
import { hotelCompare, hotelLanes, hotelMeasures, hotelWindow, type HotelData, type RoomSpan } from "@/components/lanes/hotel-set";
import type { LaneSet } from "@/components/lanes/build";
import { isActive, type Episode } from "@/data/episodes";
import { pickEpisode, useExplore, type ExploreState } from "@/data/explore";
import { bundleFile, dailyOf, seriesOf, SITE } from "@/data/fields/bundle";
import { perCooling } from "@/data/fields/cooling";
import {
  keptLimit,
  readingsSpan,
  roomsOfCards,
  useHotelNight,
  type HotelNight,
  type Read,
} from "@/data/fields/hotel";
import { isRunning, needsYou, useInbox, type TodayItem } from "@/data/fields/today";
import { campusOf } from "@/data/fields/explore";
import { HOTEL_SITE } from "@/data/hotel";
import { HOUR } from "@/data/time";
import type { DailyEnergy, Series } from "@/data/types";
import { isoDay } from "@/lib/format";

/**
 * What Charts draws, from the store, for either site. The campus reads Explore's fields (the campus, its faults and the
 * hourly and daily readings of the bundle) and the findings Explore lists; the hotel reads its own bundle (the guest
 * rooms' hours in `rooms.json`, the tower's meter in `hourly.json` and `series.json`) and the cards of its own copy.
 * Both come out as one `ChartsModel`, so the screen is the same for both and holds nothing that belongs to one site.
 */

export type { Measure, Range };

/** A finding Charts can open on: where it is and, for the campus, the episode behind it. */
export interface ChartFinding {
  id: string;
  title: string;
  building: string | null;
  zones: string[];
  /** Running at the store's last hour. */
  running: boolean;
  /** The first hour it was seen, and the instant it ended (null while it runs). */
  from: number;
  to: number | null;
  /** The campus's finding in time (its marks and sentence are Explore's); null on the hotel. */
  episode: Episode | null;
  /** The hours the finding covered in each room it is on (the hotel); null on the campus. */
  spans: ReadonlyMap<string, readonly RoomSpan[]> | null;
}

/** What the page has chosen, resolved against the model: every field is a value the model offers. */
export interface Selection {
  finding: ChartFinding | null;
  building: string;
  zone: string | null;
  range: Range;
  measures: Measure[];
  available: Measure[];
  reference: boolean;
  vs: string | null;
  choices: { value: string; label: string }[];
  /** The midday of the day a link names (`day=2026-10-20`), for the time cursor; `null` with none named. */
  day: number | null;
}

export interface Query {
  building: string;
  zone: string | null;
  range: Range;
  measures: readonly Measure[];
  reference: boolean;
  finding: ChartFinding | null;
  vs: string | null;
}

export interface ChartsModel {
  site: "campus" | "hotel";
  /** The one clock: the last hour the readings cover. */
  clock: { meta: { as_of: string } };
  /** The findings to open on, the ones that need someone first. */
  findings: ChartFinding[];
  /** The finding a link names, running or ended; `null` for "none"; with none named, the first running one. */
  pick: (param: string | null) => ChartFinding | null;
  buildings: { id: string; name: string; hourly: boolean }[];
  /** The room groups of a building the picker offers, from the readings (a hotel's: the rooms of the open finding). */
  zones: (building: string, finding: ChartFinding | null) => { id: string; label: string }[];
  ranges: { value: Range; label: string }[];
  /** The range a finding opens on: the hours it ran in, else the days. */
  rangeFor: (finding: ChartFinding | null) => Range;
  /** The narrowest range that holds a moment: its hours where the readings reach it, else the days. */
  rangeAt: (t: number) => Range;
  measures: (q: Pick<Query, "building" | "zone" | "range">) => Measure[];
  compare: (q: Pick<Query, "building" | "zone" | "range">) => { value: string; label: string }[];
  lanes: (q: Query) => LaneSet | null;
  /** Whether the row set carries a line the "Targets" switch can hide. */
  hasTargets: (q: Pick<Query, "range"> & { measures: readonly Measure[] }) => boolean;
  /** What the by-day view says about the hours: "By day: cooling only. Hourly readings cover 1–31 Oct." */
  dayNote: string;
  /** Why a place has no hourly readings, in one sentence. */
  emptyBody: (building: string) => string;
  placeName: (building: string, zone: string | null) => string;
}

// --- Picking from the URL ---------------------------------------------------------------------------------------------

/**
 * The selection a link names, resolved against what the model offers; a name it does not offer is dropped. With no
 * finding named, the page opens on the first one running now, in its building and room group, over the hours it ran in.
 */
export function selectionOf(model: ChartsModel, params: URLSearchParams): Selection {
  // A link to one day ("Days like this") shows that day's readings as they are: no finding unless it names one too.
  const dp = params.get("day");
  const noon = dp && /^\d{4}-\d{2}-\d{2}$/.test(dp) ? isoDay(dp).getTime() : Number.NaN;
  const day = Number.isNaN(noon) ? null : noon;
  const finding = model.pick(params.get("finding") ?? (day === null ? null : "none"));
  const building = model.buildings.find((b) => b.id === params.get("building"))?.id ?? finding?.building ?? model.buildings.find((b) => b.hourly)?.id ?? model.buildings[0]?.id ?? "";
  const zones = model.zones(building, finding);
  const zp = params.get("zone");
  const own = finding?.building === building ? finding.zones.find((z) => zones.some((x) => x.id === z)) : undefined;
  const zone = zp === "all" ? null : zp && zones.some((z) => z.id === zp) ? zp : (own ?? null);
  const rp = params.get("range");
  const range = model.ranges.find((r) => r.value === rp)?.value ?? (day === null ? model.rangeFor(finding) : model.rangeAt(day));
  const available = model.measures({ building, zone, range });
  const shown = params.get("show");
  const wanted = shown === null ? null : shown.split(",");
  const measures = wanted === null ? available : available.filter((m) => wanted.includes(m));
  const choices = model.compare({ building, zone: daily(range) ? null : zone, range });
  const vp = params.get("vs");
  const vs = vp && choices.some((c) => c.value === vp) ? vp : null;
  return { finding, building, zone, range, measures, available, reference: params.get("ref") !== "0", vs, choices, day };
}

// --- The campus -----------------------------------------------------------------------------------------------------

type CampusInputs = Pick<ExploreState, "data" | "names" | "episodes" | "needs" | "all"> & { perCooling: number };

export function campusModel({ data, names, episodes, needs, all, perCooling }: CampusInputs): ChartsModel {
  const asOf = new Date(data.meta.as_of).getTime();
  const chart: Data = { campus: data.campus, series: data.series, daily: data.daily, perCooling };
  const finding = (e: Episode): ChartFinding => ({
    id: e.id,
    title: e.title,
    building: e.building,
    zones: e.zones,
    running: isActive(e, asOf),
    from: e.from,
    to: e.to,
    episode: e,
    spans: null,
  });
  const byId = new Map(episodes.map((e) => [e.id, e]));
  const findings = needs.flatMap((n) => byId.get(n.id) ?? []).map(finding);
  const pick = (param: string | null): ChartFinding | null => {
    const e = pickEpisode({ needs, all, episodes }, param, null, asOf);
    return e ? (findings.find((f) => f.id === e.id) ?? finding(e)) : null;
  };

  const week = hourlyWindow(data.series, "week");
  const month = hourlyWindow(data.series, "month");
  const span = dailySpan(data.daily);
  const last = (t1: number) => t1 - HOUR;
  const ranges: ChartsModel["ranges"] = [
    { value: "week", label: spanWords(week.t0, last(week.t1)) },
    { value: "month", label: spanWords(month.t0, last(month.t1)) },
    ...(span ? [{ value: "year" as const, label: "Past year by day" }] : []),
  ];
  const buildings = data.campus.buildings.map((b) => ({ id: b.id, name: b.name, hourly: hasHourly(chart, b.id) }));
  const covered = buildings.filter((b) => b.hourly).map((b) => b.name);

  return {
    site: "campus",
    clock: data,
    findings,
    pick,
    buildings,
    zones: (building) => zonesWithReadings(chart, building).map((z) => ({ id: z.id, label: names.zone(z.id) })),
    ranges,
    rangeFor: (f) => {
      const end = f?.to;
      if (end === undefined || end === null || end > week.t0) return "week";
      return end > month.t0 ? "month" : span ? "year" : "week";
    },
    rangeAt: (t) => (t >= week.t0 ? "week" : t >= month.t0 ? "month" : span ? "year" : "week"),
    measures: ({ building, zone, range }) => measuresFor(chart, building, zone, range),
    compare: ({ building, zone, range }) => compareChoices(chart, names, building, zone, range),
    lanes: (q) => chartLanes(chart, names, { ...q, finding: q.finding?.episode ?? null }),
    hasTargets: (q) => !daily(q.range),
    dayNote: `By day: cooling only. Hourly readings cover ${spanWords(month.t0, last(month.t1))}.`,
    emptyBody: (building) =>
      `The exported hourly readings cover ${covered.length ? list(covered) : "no building"}. ${names.building(building)} has its cooling by day.`,
    placeName: (building, zone) => [names.building(building), zone ? names.zone(zone) : null].filter(Boolean).join(" · "),
  };
}

/** "A", "A and B", "A, B and C". */
const list = (xs: readonly string[]): string => (xs.length < 2 ? (xs[0] ?? "") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1] ?? ""}`);

/**
 * The site's plant electricity per kWh of cooling, from its manifest. A manifest that does not state the plant's kW per
 * ton is an error: Charts shows electricity, and would otherwise have to make the factor up.
 */
function usePerCooling(site: string): Read<number> {
  const [read, setRead] = useState<{ site: string; read: Read<number> }>({ site, read: { phase: "loading" } });
  useEffect(() => {
    let live = true;
    perCooling(site).then(
      (value) => {
        if (!live) return;
        setRead({
          site,
          read: value === null ? { phase: "error", error: new Error("This site's data does not state the cooling plant's electricity per ton, so Charts cannot show electricity.") } : { phase: "ready", value },
        });
      },
      (error: unknown) => {
        if (live) setRead({ site, read: { phase: "error", error: error instanceof Error ? error : new Error(String(error)) } });
      },
    );
    return () => {
      live = false;
    };
  }, [site]);
  return read.site === site ? read.read : { phase: "loading" };
}

/** The campus, ready or not: Charts waits for the cards, since the page opens on one. */
export function useCampusCharts(): Read<ChartsModel> & { retry: () => void } {
  const explore = useExplore();
  const factor = usePerCooling(SITE);
  const { data, names, episodes, needs, all, inbox, retry } = explore;
  const per = factor.phase === "ready" ? factor.value : null;
  const model = useMemo(
    () => (inbox.phase === "ready" && per !== null ? campusModel({ data, names, episodes, needs, all, perCooling: per }) : null),
    [inbox.phase, data, names, episodes, needs, all, per],
  );
  if (inbox.phase === "error") return { phase: "error", error: inbox.error, retry };
  if (factor.phase === "error") return { phase: "error", error: factor.error, retry };
  return model ? { phase: "ready", value: model, retry } : { phase: "loading", retry };
}

// --- The hotel ------------------------------------------------------------------------------------------------------

export interface HotelFiles {
  series: Series;
  daily: DailyEnergy;
}

export interface HotelInputs {
  night: Pick<HotelNight, "tower" | "findings" | "readings" | "rules" | "runs">;
  items: readonly TodayItem[];
  files: HotelFiles;
  /** The humidity limit the visitor kept, else the rule's. */
  limit?: number | null;
  /** Plant electricity per kWh of cooling, from the hotel's manifest. */
  perCooling: number;
}

const at = (local: string) => Date.parse(`${local}+03:00`);

export function hotelModel({ night, items, files, limit = null, perCooling: per }: HotelInputs): ChartsModel {
  const { tower, readings } = night;
  const building = campusOf(night.runs.tower).buildings[0];
  if (!building) throw new Error("the hotel has no building");
  const meter = `${building.code}-M-CHW`;
  const data: HotelData = { series: files.series, daily: files.daily, readings, building: { id: building.id, name: building.name, meter }, perCooling: per };
  const last = readingsSpan(readings).last;
  const asOf = at(last);
  const roomOf = new Map(tower.rooms.map((r) => [r.zone, r]));
  const roomName = (zone: string) => roomOf.get(zone)?.name ?? zone;
  const byCard = roomsOfCards(night.findings);

  const finding = (item: TodayItem): ChartFinding => {
    const card = item.card;
    const rooms = byCard.get(card.id) ?? new Map<string, boolean>();
    // The rooms with a reading, the ones still open first.
    const zones = [...rooms].filter(([z]) => readings.temp.has(z)).sort(([, a], [, b]) => Number(b) - Number(a)).map(([z]) => z);
    const mine = night.findings.filter((f) => f.card === card.id);
    const spans = new Map<string, RoomSpan[]>();
    for (const f of mine) spans.set(f.zone, [...(spans.get(f.zone) ?? []), { from: at(f.from), to: f.open ? null : at(f.to) + HOUR }]);
    const starts = mine.map((f) => at(f.from));
    return {
      id: card.id,
      title: card.title,
      building: building.id,
      zones,
      running: isRunning(card),
      from: starts.length ? Math.min(...starts) : asOf,
      to: mine.some((f) => f.open) ? null : mine.length ? Math.max(...mine.map((f) => at(f.to) + HOUR)) : asOf,
      episode: null,
      spans,
    };
  };
  // Cards on guest rooms that the readings cover, the ones that need someone and still run first.
  const cards = items.filter((i) => (byCard.get(i.card.id) ?? new Map()).size > 0);
  const rank = (i: TodayItem) => (isRunning(i.card) ? (needsYou(i.card) ? 0 : 1) : 2);
  const findings = [...cards].sort((a, b) => rank(a) - rank(b) || a.card.rank - b.card.rank).map(finding);
  const pick = (param: string | null): ChartFinding | null => {
    if (param === "none") return null;
    if (param) return findings.find((f) => f.id === param) ?? null;
    return findings.find((f) => f.running) ?? null;
  };

  const win = hotelWindow(readings);
  const span = dailySpan(files.daily);
  const ranges: ChartsModel["ranges"] = [
    { value: "week", label: spanWords(win.t0, win.t1 - HOUR) },
    ...(span ? [{ value: "year" as const, label: "Past year by day" }] : []),
  ];
  const humidityLimit = limit ?? keptLimit() ?? night.rules.humidityLimit;
  const zonesOf = (f: ChartFinding | null) => (f ? f.zones.map((z) => ({ id: z, label: roomName(z) })) : []);

  return {
    site: "hotel",
    clock: { meta: { as_of: `${last}+03:00` } },
    findings,
    pick,
    buildings: [{ id: building.id, name: building.name, hourly: true }],
    zones: (_, f) => zonesOf(f),
    ranges,
    rangeFor: () => "week",
    rangeAt: (t) => (t >= win.t0 || !span ? "week" : "year"),
    measures: ({ zone, range }) => hotelMeasures(data, zone, range),
    compare: ({ zone, range }) => {
      const zones = findings.flatMap((f) => f.zones);
      return range === "year" ? [] : hotelCompare(data, [...new Set(zones)], zone).map((z) => ({ value: z, label: roomName(z) }));
    },
    lanes: (q) =>
      hotelLanes(data, {
        zone: q.zone,
        range: q.range,
        measures: q.measures,
        reference: q.reference,
        humidityLimit,
        spans: q.finding?.spans ?? null,
        point: q.finding?.title ?? null,
        vs: q.vs,
        roomName,
      }),
    hasTargets: (q) => q.range !== "year" && q.measures.includes("humidity"),
    dayNote: `By day: cooling only. Room readings cover ${spanWords(win.t0, win.t1 - HOUR)}.`,
    emptyBody: () => "The hotel's bundle has no readings for this place.",
    placeName: (_, zone) => (zone ? `${building.name} · ${roomName(zone)}` : building.name),
  };
}

/** The hotel's bundle files beside its readings: the tower's meter by hour and its days. */
function useHotelFiles(): Read<HotelFiles> {
  const [read, setRead] = useState<Read<HotelFiles>>({ phase: "loading" });
  useEffect(() => {
    let live = true;
    Promise.all([bundleFile("hourly.json", HOTEL_SITE), bundleFile("series.json", HOTEL_SITE)]).then(
      ([hourly, series]) => {
        if (!live) return;
        try {
          setRead({ phase: "ready", value: { series: seriesOf(hourly), daily: dailyOf(series) } });
        } catch (error) {
          setRead({ phase: "error", error: error instanceof Error ? error : new Error(String(error)) });
        }
      },
      (error: unknown) => {
        if (live) setRead({ phase: "error", error: error instanceof Error ? error : new Error(String(error)) });
      },
    );
    return () => {
      live = false;
    };
  }, []);
  return read;
}

export function useHotelCharts(): Read<ChartsModel> & { retry: () => void } {
  const night = useHotelNight();
  const { inbox, retry } = useInbox(HOTEL_SITE);
  const files = useHotelFiles();
  const factor = usePerCooling(HOTEL_SITE);
  const model = useMemo(
    () =>
      night.phase === "ready" && inbox.phase === "ready" && files.phase === "ready" && factor.phase === "ready"
        ? hotelModel({ night: night.value, items: inbox.value.items, files: files.value, perCooling: factor.value })
        : null,
    [night, inbox, files, factor],
  );
  const failed = [night, inbox, files, factor].find((r) => r.phase === "error");
  if (failed?.phase === "error") return { phase: "error", error: failed.error, retry };
  return model ? { phase: "ready", value: model, retry } : { phase: "loading", retry };
}
