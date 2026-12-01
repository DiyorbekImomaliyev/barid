import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { beforeAll, describe, expect, it } from "vitest";

import { bookedFn, ranges, stripFor, type Strip } from "@/components/lane-sets";
import { episodesOf, type Episode } from "@/data/episodes";
import { campusOf, faultsOf, rulesOf } from "@/data/fields/explore";
import { dailyOf, seriesOf } from "@/data/fields/bundle";
import { namesOf } from "@/data/names";
import { Catalogue } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery } from "@/relate/types";
import { bundle, newDb } from "@/test/relate";

const SITE = "qa-doh-campus";
const json = (path: string): unknown => JSON.parse(readFileSync(fileURLToPath(new URL(`../../public/${path}`, import.meta.url)), "utf8"));
const HOUR = 3_600_000;

describe("ranges", () => {
  it("merges contiguous flagged steps and leaves gaps", () => {
    const times = [0, 1, 2, 3, 4].map((i) => i * HOUR);
    expect(ranges(times, [true, true, false, true, true], HOUR)).toEqual([
      { from: 0, to: 2 * HOUR },
      { from: 3 * HOUR, to: 5 * HOUR },
    ]);
    expect(ranges(times, [false, false, false, false, false], HOUR)).toEqual([]);
  });
});

describe("the lanes behind a finding, on the store", () => {
  let episodes: Episode[];
  let data: Parameters<typeof stripFor>[0];

  beforeAll(async () => {
    const { manifest, graph } = bundle(SITE);
    const db = newDb();
    prepareStore(db, manifest.schema, graph, manifest.types);
    const catalogue = new Catalogue(new Engine(db, "memory"), (json(`data/${SITE}/catalog.json`) as { queries: CatalogQuery[] }).queries);
    const campus = campusOf(await catalogue.run("web_explore_campus", {}));
    const faults = faultsOf(await catalogue.run("web_explore_faults", {}));
    const rules = rulesOf(await catalogue.run("web_explore_rules", {}));
    data = { campus, series: seriesOf(json(`data/${SITE}/hourly.json`)), daily: dailyOf(json(`data/${SITE}/series.json`)) };
    episodes = episodesOf({ campus, faults, rules }, namesOf({ campus }), []);
  }, 60_000);

  const lanes = (strip: Strip) => {
    if (strip.kind !== "lanes") throw new Error(strip.text);
    return strip;
  };
  const running = (rule: string) => {
    const e = episodes.find((x) => x.rule === rule && x.to === null);
    if (!e) throw new Error(`no running finding of ${rule}`);
    return e;
  };

  it("shows a room group's temperature against its setpoint and whether a class was booked, over its last days", () => {
    const { set, note } = lanes(stripFor(data, running("zone_overcooled_unscheduled")));
    expect(note).toBeNull();
    expect(set.times).toHaveLength(72);
    expect(set.lanes.map((l) => [l.id, l.kind])).toEqual([
      ["temp", "value"],
      ["class", "state"],
    ]);
    const temp = set.lanes[0];
    expect(temp?.kind === "value" && temp.point).toMatch(/^Cooled to \d+\.\d °C with no class$/);
    expect(temp?.kind === "value" && temp.compare).toMatchObject({ label: "Setpoint", dashed: true });
    // The hours it ran are marked, and the timetable is shaded where a class was booked.
    expect(set.waste.length).toBeGreaterThan(0);
    expect(set.calendar.length).toBeGreaterThanOrEqual(3);
  });

  it("shows an air unit's cooling against the timetable, or its supply air against its target", () => {
    const weekend = lanes(stripFor(data, running("ahu_cooling_on_weekend")));
    const cooling = weekend.set.lanes[0];
    expect(cooling?.id).toBe("cooling");
    // A closed-day finding marks the closed days only: an office unit's working day is not waste.
    expect(cooling?.kind === "value" && cooling.point).toMatch(/^Cooled \d+ kWh on a closed day$/);
    expect(weekend.set.lanes.map((l) => l.id)).toEqual(["cooling", "open"]);
    const closedDays = new Set(weekend.set.calendar.filter((c) => c.label === "Closed" || c.label === "Saturday").map((c) => c.from));
    expect(closedDays.size).toBeGreaterThan(0);
    for (const w of weekend.set.waste) expect(weekend.set.calendar.find((c) => c.from <= w.from && w.from < c.to)?.label).toMatch(/Closed|Saturday/);
    expect(cooling?.kind === "value" && cooling.values.some((v) => v !== null && v > 0)).toBe(true);
    const supply = lanes(stripFor(data, running("ahu_sat_high_cooling_saturated")));
    const lane = supply.set.lanes[0];
    expect(lane?.kind === "value" && lane.point).toMatch(/^Supply air \d+\.\d °C above its target$/);
    expect(supply.set.lanes.map((l) => l.id)).toEqual(["supply", "fan"]);
  });

  it("shows a cooling station's supply and return", () => {
    const { set } = lanes(stripFor(data, running("ets_low_delta_t")));
    const lane = set.lanes[0];
    expect(lane?.kind === "value" && lane.point).toMatch(/^Returns only \d+\.\d °C warmer than it supplies$/);
    expect(lane?.kind === "value" && lane.compare?.label).toBe("Supply");
  });

  it("reads an ended finding outside the hourly readings from the daily series, and says so", () => {
    const ended = episodes.find((e) => e.id === "zone_overcooled_unscheduled:LH-L1-Z4:20251221T0700");
    if (!ended) throw new Error("the December finding is missing");
    const { set, note } = lanes(stripFor(data, ended));
    expect(set.step).toBe(24 * HOUR);
    expect(set.waste.length).toBeGreaterThan(0);
    expect(note).toMatch(/^Hourly readings are kept for the last 31 days only/);
  });

  it("never answers 'No hourly lanes yet': a lane set, or the reason there is none", () => {
    let none = 0;
    for (const e of episodes) {
      const strip = stripFor(data, e);
      if (strip.kind === "none") {
        none += 1;
        expect(strip.text.length).toBeGreaterThan(10);
        expect(strip.text).not.toMatch(/No hourly lanes yet/);
      }
    }
    // Findings older than the year of daily readings have nothing to draw.
    expect(none).toBeLessThan(episodes.length);
  });

  it("books a room group only on days with classes, from its rooms' meetings", () => {
    const meeting = data.campus.meetings.find((m) => m.regime === "regular");
    const zone = data.campus.rooms.find((r) => r.id === meeting?.room)?.zone;
    if (!meeting || !zone) throw new Error("the store has no regular meeting");
    const booked = bookedFn(data, [zone]);
    // A term day in October 2026 with the meeting's weekday (Monday is 1): booked in its hour, not in the small hours.
    const day = [...data.daily.values()].find((d) => d.day.startsWith("2026-10") && d.day_type === "term" && ((new Date(`${d.day}T12:00:00+03:00`).getUTCDay() + 6) % 7) + 1 === meeting.dow);
    if (!day) throw new Error("no such term day");
    const start = Date.parse(`${day.day}T00:00:00+03:00`) + meeting.start * 60_000;
    expect(booked(Math.floor(start / HOUR) * HOUR)).toBe(true);
    expect(booked(Date.parse(`${day.day}T03:00:00+03:00`))).toBe(false);
    // A closed day has no classes.
    const closed = [...data.daily.values()].find((d) => d.day_type === "closed");
    expect(booked(Date.parse(`${closed?.day ?? ""}T10:00:00+03:00`))).toBe(false);
  });
});
