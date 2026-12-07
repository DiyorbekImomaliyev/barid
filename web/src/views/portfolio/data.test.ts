import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { Catalogue } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery } from "@/relate/types";
import { bundle, newDb, portfolioEntry } from "@/test/relate";

import { appSite, causesOf, causeWords, PORTFOLIO, rulesOf, sitesOf, window12 } from "./data";

/** The screen's shaping, on the rows the committed portfolio bundle gives in the browser's engine. */
describe.skipIf(!portfolioEntry())("the portfolio screen's reads", () => {
  const { manifest, graph } = bundle(PORTFOLIO);
  const db = newDb();
  prepareStore(db, manifest.schema, graph, manifest.types);
  const file = fileURLToPath(new URL(`../../../public/data/${PORTFOLIO}/catalog.json`, import.meta.url));
  const catalogue = new Catalogue(new Engine(db, "memory"), (JSON.parse(readFileSync(file, "utf8")) as { queries: CatalogQuery[] }).queries);

  async function read() {
    const sites = await catalogue.run("portfolio_sites", {});
    const last = sites.rows.map((r) => (typeof r.last_month === "string" ? r.last_month : "")).sort().at(-1) ?? "";
    const span = window12(last);
    const energy = await catalogue.run("portfolio_energy_by_month", { building: null, ...span, limit: 500 });
    const outcomes = await catalogue.run("portfolio_outcomes", { limit: 100 });
    return { sites, energy, outcomes, last };
  }

  it("gives each site card twelve months whose sum is the site's own twelve-month figure", async () => {
    const { sites, energy, outcomes } = await read();
    const { cards, months, peak } = sitesOf(sites, energy, outcomes);
    expect(cards.map((c) => c.app)).toEqual(["campus", "hotel"]);
    expect(months).toHaveLength(12);
    for (const card of cards) {
      const sum = card.months.reduce((n, m) => n + m.kwh, 0);
      // Both are sums of the same monthly figures; the store adds them in tenths of a kWh.
      expect(Math.abs(sum - card.kwh12)).toBeLessThan(0.05 * card.months.length * 5);
      expect(Math.max(...card.months.map((m) => m.kwh))).toBeLessThanOrEqual(peak);
    }
    expect(peak).toBe(Math.max(...cards.flatMap((c) => c.months.map((m) => m.kwh))));
  });

  it("gives each site the fix that measured best there, with its likely range", async () => {
    const { sites, energy, outcomes } = await read();
    const { cards } = sitesOf(sites, energy, outcomes);
    for (const card of cards) {
      const first = outcomes.rows.find((r) => r.site === card.site);
      expect(card.fix?.intervention ?? null).toBe(first?.intervention ?? null);
      if (card.fix?.low != null && card.fix.high !== null) {
        expect(card.fix.includesZero).toBe(card.fix.low <= 0 && card.fix.high >= 0);
      }
    }
  });

  it("lists the rules with something open, kWh first as the query ranks them", async () => {
    const rules = rulesOf(await catalogue.run("portfolio_rule_waste", { limit: 100 }));
    expect(rules.length).toBeGreaterThan(0);
    expect(rules.every((r) => r.open > 0)).toBe(true);
    const priced = rules.filter((r) => r.kwhPerYear !== null).map((r) => r.kwhPerYear ?? 0);
    expect(priced).toEqual([...priced].sort((a, b) => b - a));
  });

  it("keeps the causes on more than one site and the ones with a measured fix", async () => {
    const causes = causesOf(await catalogue.run("portfolio_repeat_causes", { limit: 100, min_sites: 1 }));
    expect(causes.length).toBeGreaterThan(0);
    for (const c of causes) expect(c.sites.length > 1 || c.fixes.length > 0).toBe(true);
    for (const c of causes) expect(c.places.reduce((n, p) => n + p.open, 0)).toBe(c.open);
  });
});

describe("the portfolio screen's words", () => {
  it("names the twelve months that end with the last one", () => {
    expect(window12("2026-10")).toEqual({ since: "2025-11-01", until: "2026-10-31" });
    expect(window12("2026-12")).toEqual({ since: "2026-01-01", until: "2026-12-31" });
  });

  it("opens a site store's own site, and none for a store the app does not show", () => {
    expect(appSite("qa-doh-campus")).toBe("campus");
    expect(appSite("qa-doh-hotel")).toBe("hotel");
    expect(appSite("elsewhere")).toBeNull();
  });

  it("puts a cause in words", () => {
    expect(causeWords("low_delta_t")).toBe("Low delta-T");
    expect(causeWords("simultaneous_heating_cooling")).toBe("Simultaneous heating cooling");
  });
});
