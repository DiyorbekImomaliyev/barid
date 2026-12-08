import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { beforeAll, describe, expect, it } from "vitest";

import { stripFor } from "@/components/lane-sets";
import { spanWords } from "@/components/lanes/chart-set";
import type { ValueLane } from "@/components/lanes/build";
import { episodesOf } from "@/data/episodes";
import { findingOf } from "@/data/explore";
import { dailyOf, seriesOf } from "@/data/fields/bundle";
import { KWH_PER_TON_HOUR, perCoolingOf } from "@/data/fields/cooling";
import { campusOf, faultsOf, rulesOf } from "@/data/fields/explore";
import { findingsOf, readingsOf, rulesOf as guestRulesOf, towerOf } from "@/data/fields/hotel";
import { itemsOf } from "@/data/fields/today";
import { namesOf } from "@/data/names";
import type { ExploreData } from "@/data/source";
import { Catalogue } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery } from "@/relate/types";
import { bundle, newDb } from "@/test/relate";

import { campusModel, hotelModel, selectionOf, type ChartsModel } from "./charts";

const json = (path: string): unknown => JSON.parse(readFileSync(fileURLToPath(new URL(`../../../public/${path}`, import.meta.url)), "utf8"));
const HOUR = 3_600_000;

/** Plant electricity per kWh of cooling, as each site's manifest states it: what the screen multiplies by. */
const perCooling = (site: string): number => {
  const value = perCoolingOf(json(`data/${site}/manifest.json`));
  if (value === null) throw new Error(`the ${site} manifest states no plant factor`);
  return value;
};

function open(site: string) {
  const { manifest, graph } = bundle(site);
  const db = newDb();
  prepareStore(db, manifest.schema, graph, manifest.types);
  return new Catalogue(new Engine(db, "memory"), (json(`data/${site}/catalog.json`) as { queries: CatalogQuery[] }).queries);
}

const params = (query = "") => new URLSearchParams(query);
const valueLane = (set: { lanes: readonly { id: string }[] } | null, id: string) => set?.lanes.find((l) => l.id === id) as ValueLane | undefined;

describe("cooling to electricity", () => {
  it("is the plant's kW per ton the manifest states, over the kWh of cooling in a ton-hour, on both sites", () => {
    for (const site of ["qa-doh-campus", "qa-doh-hotel"]) {
      const sentence = (json(`data/${site}/manifest.json`) as { impact_assumptions: string }).impact_assumptions;
      const plant = Number(/plant electricity at ([\d.]+) kW\/TR/.exec(sentence)?.[1]);
      expect(plant).toBeGreaterThan(0);
      expect(perCooling(site)).toBeCloseTo(plant / KWH_PER_TON_HOUR, 12);
    }
  });

  it("is null where the manifest does not state the plant's kW per ton", () => {
    expect(perCoolingOf({ impact_assumptions: "electricity to CO2 at 0.4606 kg/kWh (a source); electricity to money at 0.130 QAR/kWh (a price)." })).toBeNull();
    expect(perCoolingOf({})).toBeNull();
  });
});

describe("Charts on the campus store", () => {
  let data: ExploreData;
  let model: ChartsModel;
  let episodes: ReturnType<typeof episodesOf>;
  let names: ReturnType<typeof namesOf>;

  beforeAll(async () => {
    const catalogue = open("qa-doh-campus");
    const campus = campusOf(await catalogue.run("web_explore_campus", {}));
    const faults = faultsOf(await catalogue.run("web_explore_faults", {}));
    const rules = rulesOf(await catalogue.run("web_explore_rules", {}));
    const all = itemsOf(await catalogue.run("agent_inbox", { building: null, limit: 500 }), await catalogue.run("web_today_context", { limit: 500 })).map(findingOf);
    const needs = all.filter((f) => f.item.card.state === "new");
    names = namesOf({ campus });
    episodes = episodesOf({ campus, faults, rules }, names, all);
    data = {
      meta: { as_of: "2026-10-31T23:00:00+03:00", store: "qa-doh-campus.rl", build: { barid: "", schema: "", relate: "", digest: "" } },
      campus,
      faults,
      rules,
      series: seriesOf(json("data/qa-doh-campus/hourly.json")),
      daily: dailyOf(json("data/qa-doh-campus/series.json")),
    };
    model = campusModel({ data, names, episodes, needs, all, perCooling: perCooling("qa-doh-campus") });
  }, 60_000);

  it("opens on a finding that is running now, in its building and room group", () => {
    const sel = selectionOf(model, params());
    expect(sel.finding?.running).toBe(true);
    expect(sel.finding?.to).toBeNull();
    expect(sel.building).toBe(sel.finding?.building);
    expect(sel.finding?.zones).toContain(sel.zone);
    expect(sel.range).toBe("week");
    expect(sel.measures).toEqual(["cooling", "units", "classes", "temp"]);
  });

  it("names the windows from the readings the bundle keeps", () => {
    expect(model.ranges).toEqual([
      { value: "week", label: "25–31 Oct" },
      { value: "month", label: "1–31 Oct" },
      { value: "year", label: "Past year by day" },
    ]);
    expect(spanWords(Date.parse("2026-09-28T00:00:00+03:00"), Date.parse("2026-10-04T00:00:00+03:00"))).toBe("28 Sep – 4 Oct");
  });

  it("keeps a selection in the URL: finding, building, room group, range, rows, comparison and targets", () => {
    const first = selectionOf(model, params());
    const lh = model.buildings.find((b) => b.name === "Lecture Hall")?.id ?? "";
    const zone = model.zones(lh, null)[0]?.id ?? "";
    const other = model.zones(first.building, null).find((z) => z.id !== zone)?.id ?? "";
    const q = `finding=none&building=${lh}&zone=${zone}&range=month&show=temp,classes&vs=${other}&ref=0`;
    const sel = selectionOf(model, params(q));
    expect([sel.finding, sel.building, sel.zone, sel.range, sel.measures, sel.vs, sel.reference]).toEqual([null, lh, zone, "month", ["classes", "temp"], other, false]);
    // A name the model does not offer is dropped, never drawn.
    const bad = selectionOf(model, params("finding=none&building=nowhere&zone=nowhere&range=break&vs=nowhere&show=outdoor"));
    expect([bad.zone, bad.range, bad.vs, bad.measures]).toEqual([null, "week", null, []]);
  });

  it("opens a named day on the range that holds it, with no finding unless the link names one", () => {
    const lh = model.buildings.find((b) => b.name === "Lecture Hall")?.id ?? "";
    const inWeek = selectionOf(model, params(`building=${lh}&day=2026-10-29`));
    expect([inWeek.finding, inWeek.building, inWeek.range, inWeek.day]).toEqual([null, lh, "week", Date.parse("2026-10-29T12:00:00+03:00")]);
    expect(selectionOf(model, params(`building=${lh}&day=2026-10-13`)).range).toBe("month");
    expect(selectionOf(model, params(`building=${lh}&day=2026-03-02`)).range).toBe("year");
    // The range a link names wins, and a day that is not a date is dropped.
    expect(selectionOf(model, params(`building=${lh}&day=2026-10-13&range=year`)).range).toBe("year");
    const bad = selectionOf(model, params("day=soon"));
    expect([bad.day, bad.finding?.id]).toEqual([null, selectionOf(model, params()).finding?.id]);
  });

  it("draws the bundle's own readings: a room group's temperature, the meter in electricity, and the days", () => {
    const sel = selectionOf(model, params());
    const set = model.lanes({ ...sel, zone: sel.zone });
    const hour = Date.parse("2026-10-30T14:00:00+03:00");
    const at = (set?.times ?? []).indexOf(hour);
    expect(at).toBeGreaterThan(0);
    const i = (hour - Date.parse(data.series.start)) / HOUR;
    expect(valueLane(set, "temp")?.values[at]).toBe(data.series.streams[`${sel.zone ?? ""}.ZN_T`]?.[i]);
    const meter = `${data.campus.buildings.find((b) => b.id === sel.building)?.code ?? ""}-M-CHW`;
    expect(valueLane(set, "chw")?.values[at]).toBeCloseTo((data.series.streams[meter]?.[i] ?? NaN) * perCooling("qa-doh-campus"), 9);
    expect(set?.t1).toBe(Date.parse("2026-11-01T00:00:00+03:00"));

    const year = model.lanes({ ...sel, range: "year", zone: null, measures: ["cooling"] });
    const day = (year?.times ?? []).indexOf(Date.parse("2026-07-15T00:00:00+03:00"));
    expect(valueLane(year, "chw")?.values[day]).toBeCloseTo((data.daily.get("2026-07-15")?.kwh[sel.building] ?? NaN) * perCooling("qa-doh-campus"), 9);
    expect(year?.times).toHaveLength(365);
  });

  it("draws a finding's room group as Explore's strip does: the same hours, the same reading", () => {
    const e = episodes.find((x) => x.fault.equipment_kind === "Zone" && x.card && x.to === null);
    if (!e) throw new Error("the store has a running room-group finding");
    const strip = stripFor(data, e);
    if (strip.kind !== "lanes") throw new Error("a running finding has hours");
    const finding = model.pick(e.id);
    const building = e.building ?? "";
    const set = model.lanes({ building, zone: e.fault.equipment, range: "week", measures: ["temp"], reference: true, finding, vs: null });
    const theirs = strip.set.lanes.find((l) => l.id === "temp") as ValueLane;
    const mine = valueLane(set, "temp");
    strip.set.times.forEach((t, k) => {
      const j = (set?.times ?? []).indexOf(t);
      expect(mine?.values[j]).toBe(theirs.values[k]);
    });
    // The bands are the strip's too, and the sentence says what the strip says.
    expect(set?.waste.length).toBeGreaterThan(0);
    for (const band of strip.set.waste) expect(set?.waste.some((w) => w.from <= band.from && band.to <= w.to)).toBe(true);
    expect(set?.takeaway).toMatch(/ °C (against a|with)/);
    expect(strip.set.takeaway).toMatch(/ °C (against a|with)/);
  });

  it("offers no row the bundle has no readings for, and says so for a building without hourly readings", () => {
    const streams = Object.fromEntries(Object.entries(data.series.streams).filter(([id]) => !id.startsWith("LIB-")));
    const without = campusModel({ data: { ...data, series: { ...data.series, streams } }, names, episodes, needs: [], all: [], perCooling: perCooling("qa-doh-campus") });
    const lib = without.buildings.find((b) => b.name === "Library");
    expect(lib?.hourly).toBe(false);
    expect(without.measures({ building: lib?.id ?? "", zone: null, range: "week" })).toEqual([]);
    expect(without.measures({ building: lib?.id ?? "", zone: null, range: "year" })).toEqual(["cooling"]);
    expect(without.emptyBody(lib?.id ?? "")).toBe("The exported hourly readings cover Administration, Engineering Laboratories and Lecture Hall. Library has its cooling by day.");
    expect(without.lanes({ building: lib?.id ?? "", zone: null, range: "week", measures: [], reference: true, finding: null, vs: null })).toBeNull();
    // The outdoor air ships as a stream of the weather station, not of a building, so it never stands in for one.
    expect(Object.keys(data.series.streams).some((id) => id.endsWith(".OAT"))).toBe(true);
  });

  it("opens on the days when the finding ended before the hours the bundle keeps", () => {
    const f = { ...(model.findings[0] ?? ({} as never)), to: Date.parse("2026-02-01T00:00:00+03:00"), running: false };
    expect(model.rangeFor(f)).toBe("year");
    expect(model.rangeFor({ ...f, to: Date.parse("2026-10-10T00:00:00+03:00") })).toBe("month");
    expect(model.rangeFor({ ...f, to: Date.parse("2026-10-30T00:00:00+03:00") })).toBe("week");
    expect(model.rangeFor(null)).toBe("week");
  });
});

describe("Charts on the hotel store", () => {
  let model: ChartsModel;
  let readings: ReturnType<typeof readingsOf>;

  beforeAll(async () => {
    const site = "qa-doh-hotel";
    const catalogue = open(site);
    const towerRun = await catalogue.run("web_explore_campus", {});
    const rulesRun = await catalogue.run("web_explore_rules", {});
    const findingsRun = await catalogue.run("fdd_room_findings", { card: null, limit: 5000 });
    readings = readingsOf(json(`data/${site}/rooms.json`));
    const items = itemsOf(await catalogue.run("agent_inbox", { building: null, limit: 500 }), await catalogue.run("web_today_context", { limit: 500 }));
    model = hotelModel({
      night: {
        tower: towerOf(towerRun),
        findings: findingsOf(findingsRun),
        readings,
        rules: guestRulesOf(rulesRun),
        runs: { tower: towerRun, stays: { rows: [], digest: "", ms: 0 } as never, findings: findingsRun, rules: rulesRun },
      },
      items,
      files: { series: seriesOf(json(`data/${site}/hourly.json`)), daily: dailyOf(json(`data/${site}/series.json`)) },
      limit: 65,
      perCooling: perCooling(site),
    });
  }, 60_000);

  it("opens on an open card and one of its rooms", () => {
    const sel = selectionOf(model, params());
    expect(sel.finding?.running).toBe(true);
    expect(sel.finding?.zones.length).toBeGreaterThan(0);
    expect(sel.finding?.zones).toContain(sel.zone);
    expect(model.site).toBe("hotel");
    expect(model.clock.meta.as_of).toBe("2026-10-31T23:00:00+03:00");
    expect(model.ranges.map((r) => r.value)).toEqual(["week", "year"]);
  });

  it("draws the hotel's own readings for the room, and offers only what exists", () => {
    const sel = selectionOf(model, params());
    expect(sel.measures).toEqual(["temp", "humidity", "occupancy", "cooling"]);
    const set = model.lanes({ ...sel });
    expect(set?.place).toContain(model.placeName(sel.building, sel.zone));
    const hour = Date.parse("2026-10-30T20:00:00+03:00");
    const at = (set?.times ?? []).indexOf(hour);
    const i = (hour - Date.parse(`${readings.start}+03:00`)) / HOUR;
    expect(valueLane(set, "temp")?.values[at]).toBe(readings.temp.get(sel.zone ?? "")?.[i]);
    expect(valueLane(set, "rh")?.values[at]).toBe(readings.rh.get(sel.zone ?? "")?.[i]);
    const occ = readings.occ.get(sel.zone ?? "")?.[i] ?? 0;
    const state = set?.lanes.find((l) => l.id === "occ");
    expect(state?.kind === "state" && state.segments.some((s) => s.label === "In" && s.from <= hour && hour < s.to)).toBe(occ > 0);
    // A whole-hotel view and the year hold the tower's cooling only.
    expect(model.measures({ building: sel.building, zone: null, range: "week" })).toEqual(["cooling"]);
    expect(model.measures({ building: sel.building, zone: sel.zone, range: "year" })).toEqual(["cooling"]);
    // No campus place is offered under the hotel.
    expect(model.buildings.map((b) => b.name)).toEqual(["QA-DOH Hotel tower"]);
    const rooms = model.compare({ building: sel.building, zone: sel.zone, range: "week" });
    expect(rooms.length).toBeGreaterThan(0);
    expect(rooms.every((c) => readings.temp.has(c.value) && c.value !== sel.zone)).toBe(true);
    expect(model.compare({ building: sel.building, zone: sel.zone, range: "year" })).toEqual([]);
    expect(set?.waste.length).toBeGreaterThan(0);
  });
});
