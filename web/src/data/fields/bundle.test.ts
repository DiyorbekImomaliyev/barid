import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { DataError } from "@/data/source";

import { bundleReader, dailyOf, seriesOf, SITE } from "./bundle";
import { FIELDS } from "./registry";

const file = (name: string): unknown => JSON.parse(readFileSync(fileURLToPath(new URL(`../../../public/data/${SITE}/${name}`, import.meta.url)), "utf8"));

describe("the bundle's hourly readings", () => {
  const series = seriesOf(file("hourly.json"));

  it("cover the store's last weeks to the end of its last day, one reading or null per hour", () => {
    const end = new Date(series.start).getTime() + series.hours * 3_600_000;
    expect(end).toBe(new Date("2026-11-01T00:00:00+03:00").getTime());
    expect(series.hours % 24).toBe(0);
    for (const values of Object.values(series.streams)) expect(values).toHaveLength(series.hours);
  });

  it("carry every room group's temperature and target, each air unit's fan, and each building's meter", () => {
    const ids = Object.keys(series.streams);
    expect(ids.filter((id) => id.endsWith(".ZN_T"))).toHaveLength(32);
    expect(ids.filter((id) => id.endsWith(".ZN_SP"))).toHaveLength(32);
    expect(ids.filter((id) => id.endsWith(".FAN_STATUS"))).toHaveLength(7);
    expect(ids.filter((id) => /^[A-Z]+-M-CHW$/.test(id)).sort()).toEqual(["ADM-M-CHW", "ENG-M-CHW", "LH-M-CHW", "LIB-M-CHW"]);
  });

  it("carry what a finding's lanes read: each air unit's own cooling and supply-air target, each station's supply and return", () => {
    const ids = Object.keys(series.streams);
    expect(ids.filter((id) => /-AHU-\d-M-CHW$/.test(id))).toHaveLength(7);
    expect(ids.filter((id) => id.endsWith(".SAT_SP"))).toHaveLength(7);
    expect(ids.filter((id) => id.endsWith(".CHWS_T"))).toHaveLength(4);
    expect(ids.filter((id) => id.endsWith(".CHWR_T"))).toHaveLength(4);
  });

  it("refuse a file whose streams do not follow its hours", () => {
    expect(() => seriesOf({ start: "2026-10-31T00:00:00+03:00", hours: 2, step: "PT1H", streams: { a: [1] } })).toThrow(/one reading per hour/);
    expect(() => seriesOf({ start: "2026-10-31T00:00:00+03:00", hours: 1, step: "P1D", streams: {} })).toThrow(/one hour/);
    expect(() => seriesOf({ hours: 1, step: "PT1H", streams: {} })).toThrow(/start/);
  });
});

describe("the bundle's daily energy", () => {
  const daily = dailyOf(file("series.json"));

  it("holds the year to the store's last day, each day's kind from the calendar, oldest first", () => {
    const days = [...daily.keys()];
    expect(days).toHaveLength(365);
    expect(days.at(-1)).toBe("2026-10-31");
    expect(days).toEqual([...days].sort());
    expect(new Set([...daily.values()].map((d) => d.day_type))).toEqual(new Set(["term", "break", "ramadan", "saturday", "closed"]));
  });

  it("gives each building's cooling that day under the building's id", () => {
    const day = daily.get("2026-10-27");
    expect(Object.keys(day?.kwh ?? {})).toEqual(expect.arrayContaining(["QA-DOH-LH", "QA-DOH-ENG", "QA-DOH-ADM", "QA-DOH-LIB"]));
    expect(day?.kwh["QA-DOH-LH"]).toBeGreaterThan(0);
  });

  it("refuses a file without a calendar", () => {
    expect(() => dailyOf({ meters: [], calendar: [] })).toThrow(/no calendar/);
  });
});

describe("the bundle reader", () => {
  it("reads each field from the file its registry entry names", async () => {
    const asked: string[] = [];
    const read = bundleReader({ read: (name) => (asked.push(name), Promise.resolve(file(name))) });
    expect((await read("daily")).size).toBe(365);
    expect((await read("series")).step).toBe("PT1H");
    expect(asked).toEqual([FIELDS.daily.origin === "bundle" ? FIELDS.daily.file : "", "hourly.json"]);
  });

  it("names a file that does not make its field as invalid data, and refuses a field that is not a bundle file", async () => {
    const read = bundleReader({ read: () => Promise.resolve({}) });
    await expect(read("series")).rejects.toMatchObject({ kind: "invalid", message: expect.stringContaining("hourly.json") as unknown });
    await expect(read("series")).rejects.toBeInstanceOf(DataError);
    await expect(read("campus")).rejects.toThrow(/no bundle reader/);
  });
});
