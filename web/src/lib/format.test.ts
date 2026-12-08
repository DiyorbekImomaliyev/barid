import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { dateFormat, day, dayYear, rough, roughly } from "./format";

const SRC = fileURLToPath(new URL("..", import.meta.url));

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return /\.tsx?$/.test(entry.name) && !/\.test\.tsx?$/.test(entry.name) ? [path] : [];
  });
}

describe("dates on screen", () => {
  it("writes every short month with three letters", () => {
    const fmt = dateFormat({ day: "numeric", month: "short", timeZone: "UTC" });
    const months = Array.from({ length: 12 }, (_, m) => fmt.format(new Date(Date.UTC(2026, m, 25))));
    expect(months).toEqual(["25 Jan", "25 Feb", "25 Mar", "25 Apr", "25 May", "25 Jun", "25 Jul", "25 Aug", "25 Sep", "25 Oct", "25 Nov", "25 Dec"]);
    expect(dateFormat({ weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(new Date("2026-09-25T00:00:00Z"))).toBe("Fri, 25 Sep 2026");
  });

  it("keeps the shared date helpers on the same months", () => {
    const at = new Date("2026-09-25T09:00:00Z");
    expect(day(at)).toBe("25 Sep");
    expect(dayYear(at)).toBe("25 Sep 2026");
  });

  it("formats a month in one place only", () => {
    const own = join(SRC, "lib", "format.ts");
    const stray = sources(SRC).filter((path) => path !== own && /Intl\.DateTimeFormat\([^)]*month:/s.test(readFileSync(path, "utf8")));
    expect(stray.map((path) => path.slice(SRC.length))).toEqual([]);
  });
});

describe("a rough estimate", () => {
  it("keeps two significant figures", () => {
    expect([9_943.1, 3_732.1, 112.2, 24.8, 3.14, 0.04, 0].map(roughly)).toEqual([9_900, 3_700, 110, 25, 3.1, 0.04, 0]);
    expect([9_943.1, 13_895, 112.2, 24.8, 3.14].map(rough)).toEqual(["9,900", "14,000", "110", "25", "3.1"]);
  });
});
