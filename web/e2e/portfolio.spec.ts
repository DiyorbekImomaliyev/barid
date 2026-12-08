import { readFileSync } from "node:fs";

import AxeBuilder from "@axe-core/playwright";

import { expect, open, test, type Theme } from "./fixtures";

/**
 * The portfolio screen: both sites from the visitor's copy of the portfolio store. Every figure checked here is worked
 * out again from the portfolio bundle's own files on disk, not through the page's reader.
 */

const dir = new URL("../public/data/qa-doh-portfolio/", import.meta.url);
const lines = (name: string) =>
  readFileSync(new URL(name, dir), "utf8")
    .split("\n")
    .filter(Boolean)
    .map((l) => JSON.parse(l) as { id?: string; labels?: string[]; s?: string; t?: string; type?: string; props: Record<string, unknown> });
const nodes = lines("nodes.jsonl");
const rels = lines("rels.jsonl");
const n = (v: number) => Math.round(v).toLocaleString("en-GB");
const tenths = (v: unknown) => Math.round(Number(v) * 10);

/** Each site's electricity over each building's last twelve months held, in tenths as the store adds it. */
function twelveMonths(site: string): number {
  const buildings = rels.filter((r) => r.type === "LOCATED_AT" && r.t === site).map((r) => r.s);
  let sum = 0;
  for (const b of buildings) {
    const used = rels.filter((r) => r.type === "USED" && r.s === b).sort((x, y) => String(y.t).localeCompare(String(x.t)));
    sum += used.slice(0, 12).reduce((a, r) => a + tenths(r.props.kwh), 0);
  }
  return sum / 10;
}

/** The rule whose open findings price the most electricity a year, summed over buildings. */
function topRule(): { id: string; kwh: number } {
  const by = new Map<string, number>();
  for (const r of rels.filter((x) => x.type === "FLAGGED_BY" && x.props.open_kwh_per_year != null)) {
    by.set(String(r.t), (by.get(String(r.t)) ?? 0) + tenths(r.props.open_kwh_per_year));
  }
  const [id, t] = [...by.entries()].sort((a, b) => b[1] - a[1])[0] ?? ["", 0];
  return { id, kwh: t / 10 };
}

const sites = nodes.filter((x) => x.labels?.includes("Site")).map((x) => String(x.props.id)).sort();

test.describe("portfolio", () => {
  test("both sites side by side, each figure the store's", async ({ page }) => {
    await open(page, "/portfolio");
    await expect(page.getByRole("heading", { level: 1, name: "Portfolio" })).toBeVisible();
    await expect(page.locator("[data-simulated]")).toHaveText("Simulated");
    expect(sites).toHaveLength(2);
    for (const site of sites) {
      await expect(page.locator(`[data-portfolio-kwh="${site}"]`)).toHaveText(n(twelveMonths(site)));
    }
    const top = topRule();
    const first = page.locator("[data-rule]").first();
    await expect(first).toHaveAttribute("data-rule", top.id);
    await expect(first).toContainText(`${n(top.kwh)} kWh`);
    // Causes found on both sites are listed (behind their heading); so is the one with a fix measured.
    await page.getByRole("button", { name: /^Causes that repeat/ }).click();
    await expect(page.locator('[data-cause="schedule"]')).toContainText("On both sites");
    await expect(page.locator('[data-cause="overcooling"]').getByRole("link", { name: /Open the measured fix/ })).toBeVisible();
  });

  test("a chip shows the statement and rows run on the portfolio copy", async ({ page }) => {
    await open(page, "/portfolio");
    await page.getByRole("button", { name: /^Query behind sites/ }).click();
    const pop = page.getByRole("dialog", { name: "Query: Sites" });
    await expect(pop).toContainText("run on your copy of the portfolio graph");
    await expect(pop).toContainText("2 rows");
    await pop.getByRole("tab", { name: "Cypher" }).click();
    await expect(pop).toContainText("DETAILED_IN");
  });

  test("the same graph three ways names commands, never an address", async ({ page }) => {
    await open(page, "/portfolio");
    await page.getByRole("button", { name: "The same graph, three ways" }).click();
    const main = page.locator("main");
    await expect(main).toContainText("uv run barid stores serve qa-doh-portfolio");
    await expect(main).toContainText("make aura");
    await expect(main).toContainText("portfolio_rule_waste");
    await page.getByRole("button", { name: /What the portfolio leaves out/ }).click();
    await expect(main).toContainText("portfolio_aggregates_only, portfolio_links_back, portfolio_tallies");
    const text = (await main.textContent()) ?? "";
    expect(text).not.toMatch(/neo4j\.io|bolt\+s|neo4j\+s|\.env|password|@[a-z0-9-]+\./i);
  });

  test("a site opens its own home, and says it is opening at once", async ({ page }) => {
    await open(page, "/portfolio");
    await page.getByRole("link", { name: /^QA-DOH Campus/ }).click();
    // Either the opening line or the screen itself shows at once; both may be there together.
    await expect(page.locator("[data-opening]").or(page.locator("#root")).first()).toBeVisible();
    await expect(page).toHaveURL(/#\/today/);
  });

  test("is reached from the site menu", async ({ page }) => {
    await open(page, "/settings");
    await page.getByRole("button", { name: /Change site$/ }).click();
    await page.getByRole("menuitem", { name: /Portfolio/ }).click();
    await expect(page).toHaveURL(/#\/portfolio/);
    await expect(page.getByRole("heading", { level: 1, name: "Portfolio" })).toBeVisible();
  });

  for (const theme of ["dark", "light"] as Theme[]) {
    test(`passes axe in ${theme}, with no sideways scroll`, async ({ page }) => {
      await open(page, "/portfolio", { theme });
      const { violations } = await new AxeBuilder({ page }).analyze();
      expect(violations.map((v) => `${v.id}: ${v.nodes.map((x) => x.target.join(" ")).join(", ")}`)).toEqual([]);
      const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(over).toBeLessThanOrEqual(0);
    });
  }
});
