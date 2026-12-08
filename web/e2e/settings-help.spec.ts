import { readFileSync } from "node:fs";

import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { expect, open, test } from "./fixtures";

/**
 * Settings and Help on both sites. Every fact is checked against the bundle's own files, read from disk here and not
 * through the page's reader: the manifest, the hourly readings, the recorded answers and the store's nodes.
 */

const SITES = [
  { name: "campus", id: "qa-doh-campus", query: "" },
  { name: "hotel", id: "qa-doh-hotel", query: "?site=hotel" },
] as const;

const dir = (id: string) => new URL(`../public/data/${id}/`, import.meta.url);
const json = (id: string, name: string): unknown => JSON.parse(readFileSync(new URL(name, dir(id)), "utf8"));

interface Manifest {
  impact_assumptions: string;
  title: string;
  versions: { schema: string; relate: string };
  counts: { nodes: number; relationships: number };
  store_counts: { labels: Record<string, number> };
  provenance: { source: string; licence: string; store: string; sources: { kind: string; title?: string; licence?: string }[] };
}

function nodes(id: string): { labels: string[]; props: Record<string, unknown> }[] {
  return readFileSync(new URL("nodes.jsonl", dir(id)), "utf8")
    .split("\n")
    .filter(Boolean)
    .map((l) => JSON.parse(l) as { labels: string[]; props: Record<string, unknown> });
}

/** The same Qatar-time reading as the page, for the last hour of the readings. */
function lastHour(id: string): string {
  const { start, hours } = json(id, "hourly.json") as { start: string; hours: number };
  const at = new Date(new Date(start).getTime() + (hours - 1) * 3_600_000);
  const day = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Qatar", weekday: "short", day: "numeric", month: "short", year: "numeric" }).format(at);
  const time = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Qatar", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(at);
  return `${day.replace(/\bSept\b/, "Sep")}, ${time}`;
}

const n = (value: number) => value.toLocaleString("en-GB");

async function noSidewaysScroll(page: Page, where: string) {
  const over = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }));
  expect(over.scroll, `${where}: page is wider than the screen`).toBeLessThanOrEqual(over.client);
}

const PLACEHOLDERS = /\b(TODO|TBD|lorem|ipsum|placeholder|coming soon|sample row|samples?)\b/i;

for (const site of SITES) {
  test.describe(site.name, () => {
    const manifest = json(site.id, "manifest.json") as Manifest;
    const sessions = (json(site.id, "sessions.json") as { sessions: { record: { usage?: { cost_usd?: number }; question?: string } }[] }).sessions;

    test("Settings: the data sources are the manifest's, one line each", async ({ page }) => {
      await open(page, `/settings${site.query}`);
      const sources = page.locator("#sources");
      await expect(sources).toContainText(manifest.title, { timeout: 20_000 });
      await expect(sources).toContainText(`Schema ${manifest.versions.schema}`);
      await expect(sources).toContainText(`relate-db ${manifest.versions.relate}`);
      await expect(sources).toContainText(lastHour(site.id));
      await expect(sources).toContainText(`${n(manifest.counts.nodes)} nodes and ${n(manifest.counts.relationships)} relationships`);
      await expect(sources).toContainText(manifest.provenance.source);
      await expect(sources).toContainText(manifest.provenance.licence);
      for (const s of manifest.provenance.sources) {
        if (s.kind !== "dataset" || !s.title || !s.licence) continue;
        await expect(sources).toContainText(s.title);
        await expect(sources).toContainText(s.licence);
      }
      const labels = manifest.store_counts.labels;
      await expect(sources).toContainText(`${n(labels.Meter ?? 0)} meters`);
      await expect(sources).toContainText(`${n(labels.Fault ?? 0)} faults`);
    });

    test("Settings: the rate is the data's, its source is shown, and the currency switch changes every money figure", async ({ page }) => {
      await open(page, `/settings${site.query}`);
      const hint = page.getByTestId("rate-hint");
      await expect(hint).toContainText("0.13", { timeout: 20_000 });
      const costs = sessions.flatMap((s) => (typeof s.record.usage?.cost_usd === "number" ? [s.record.usage.cost_usd] : []));
      const recorded = page.getByTestId("recorded-line");
      if (site.name === "campus") {
        const outcome = nodes(site.id).find((x) => typeof x.props.impact_assumptions === "string");
        const sentence = outcome?.props.impact_assumptions as string;
        const source = /illustrative [\d.]+ QAR\/kWh \(([^)]*)\)/.exec(sentence)?.[1] ?? "";
        expect(source).not.toBe("");
        await expect(hint).toContainText(source);
      }
      // Both sites ship recorded answers: the line counts this site's and what they cost, from its sessions file.
      expect(costs.length).toBeGreaterThan(0);
      await expect(recorded).toContainText(`${String(costs.length)} recordings`);
      await expect(recorded).toContainText(`$${costs.reduce((a, b) => a + b, 0).toFixed(2)} in all`);

      // US dollars by default: the rate says dollars first, and the rate box is in dollars.
      await expect(hint).toContainText("$0.036 per kWh");
      await expect(page.getByLabel("Electricity rate, $ per kWh")).toBeVisible();
      await page.getByRole("radio", { name: "Qatari riyal (QAR)" }).click();
      await expect(hint).toContainText("QAR 0.13 per kWh of electricity");
      await expect(hint).not.toContainText("$0.036");
      await expect(page.getByLabel("Electricity rate, QAR per kWh")).toBeVisible();
      if (site.name === "campus") {
        await expect(recorded).toContainText("QAR");
        await expect(recorded).not.toContainText("$");
        await page.getByRole("radio", { name: "US dollars" }).click();
        await expect(recorded).toContainText("$");
        await expect(recorded).not.toContainText("QAR");
      }
    });

    test("Settings: a live question is a command to copy, and nothing asks for a key", async ({ page, context }) => {
      await context.grantPermissions(["clipboard-read", "clipboard-write"]);
      await open(page, `/settings${site.query}`);
      const command = page.getByTestId("ask-command");
      await expect(command).toBeVisible({ timeout: 20_000 });
      const text = (await command.textContent()) ?? "";
      expect(text).toMatch(/^uv run barid agent ask --store stores\/qa-doh-(campus|hotel)\.rl "/);
      expect(text).toContain(`stores/${manifest.provenance.store}`);
      const first = sessions.map((s) => s.record.question ?? "").sort((a, b) => a.length - b.length)[0];
      if (first) expect(text).toContain(first.replace(/"/g, '\\"'));
      await page.getByRole("button", { name: "Copy" }).click();
      await expect(page.getByRole("button", { name: "Copied" })).toBeVisible();
      expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(text);
      // The section's sentence sits behind its mark.
      await page.locator("#live").getByRole("button", { name: /^About / }).click();
      await expect(page.getByRole("dialog")).toContainText("never asks for a key");
      await page.keyboard.press("Escape");
      await expect(page.locator("#live")).toContainText("paid by you");
      // The one text field on the page is the rate.
      const fields = await page.locator("#main input, #main textarea").evaluateAll((els) => els.map((e) => e.getAttribute("aria-label") ?? ""));
      expect(fields).toHaveLength(1);
      expect(fields[0]).toMatch(/^Electricity rate/);
      await expect(page.locator('input[type="password"]')).toHaveCount(0);
    });

    test("Help: simulated or measured, the factors with their sources, the glossary and the keys", async ({ page }) => {
      await open(page, `/help${site.query}`);
      await expect(page.locator("#data")).toContainText("Nothing here is a real building");
      await expect(page.getByTestId("made-by")).toHaveText(manifest.provenance.source, { timeout: 20_000 });
      const measured = (manifest.store_counts.labels.Outcome ?? 0) > 0;
      await expect(page.locator("#data")).toContainText(measured ? "Verified: a measured saving" : "Nothing is measured on this site yet");

      const row = (key: string) => page.locator(`#figures tr[data-step="${key}"]`);
      await expect(row("tariff")).toContainText("$0.036 per kWh of electricity (QAR 0.13)");
      await expect(row("grid")).toContainText("0.4606 kg per kWh");
      await expect(row("plant")).toContainText("0.90 kW per ton");
      await expect(row("plant")).toContainText(/KAHRAMAA/);
      await expect(row("tariff")).toContainText(/GlobalPetrolPrices/);
      await expect(row("grid")).toContainText(/IEA/);
      expect(manifest.impact_assumptions).toContain("0.90 kW/TR");
      if (site.name === "campus") {
        const outcome = nodes(site.id).find((x) => typeof x.props.impact_assumptions === "string");
        expect(outcome?.props.impact_assumptions).toBe(manifest.impact_assumptions);
      }
      await expect(page.locator("#figures")).toContainText("not a district-cooling bill".replace("not", "It is not"));

      // The glossary: the product's own words; campus words only on the campus.
      const glossary = page.locator("#glossary");
      for (const term of ["Finding", "Card", "Estimate", "Measured", "Verified", "Safety floor", "Note", "Work order", "Ledger", "Baseline", "Likely range", "Show why", "Show your work"]) {
        await expect(glossary.getByText(term, { exact: true })).toBeVisible();
      }
      await expect(glossary.getByText("Room group", { exact: true })).toHaveCount(site.name === "campus" ? 1 : 0);
      await expect(glossary.getByText("Room state", { exact: true })).toHaveCount(site.name === "hotel" ? 1 : 0);
    });

    test("Settings and Help: no placeholder words, no sideways scroll, axe is clean", async ({ page }) => {
      for (const route of ["/settings", "/help"]) {
        await open(page, `${route}${site.query}`);
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
        await expect(page.locator("#root")).not.toContainText("Barid could not read", { timeout: 20_000 });
        await page.waitForFunction(() => document.querySelector(".animate-pulse, [data-skeleton]") === null, undefined, { timeout: 20_000 }).catch(() => undefined);
        const words = await page.evaluate(() => (document.getElementById("main") ?? document.body).innerText);
        expect(words, `${route} placeholder`).not.toMatch(PLACEHOLDERS);
        await noSidewaysScroll(page, `${route} (${site.name})`);
        const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
        const bad = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((x) => x.target.join(" ")).join(" | ")}`);
        expect(bad, route).toEqual([]);
      }
    });
  });
}

test("Help: the shortcuts do what they say", async ({ page, isMobile }) => {
  test.skip(isMobile, "keys need a keyboard");
  await open(page, "/help#keys");
  await page.keyboard.press("g");
  await page.keyboard.press("s");
  await expect(page).toHaveURL(/#\/savings/);
  await page.keyboard.press("?");
  await expect(page).toHaveURL(/#\/help/);
  await page.keyboard.press("/");
  await expect(page.locator("#global-search")).toBeFocused();
  await page.keyboard.press("Escape");
  await page.locator("body").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("g");
  await page.keyboard.press("h");
  await expect(page).toHaveURL(/#\/today/);
});

test("Settings: a decision made on Review is kept, and Forget my decisions puts the card back", async ({ page }) => {
  const card = "C-zone_too_cold:ENG-L1-Z2:20260906T1600";
  await open(page, "/today");
  const needs = page.getByRole("radio", { name: /^Needs you/ });
  const before = (await needs.textContent()) ?? "";
  await open(page, `/findings/${encodeURIComponent(card)}/review`);
  await page.getByRole("button", { name: /^Approve/ }).click();
  await expect(page.getByRole("button", { name: "Undo" }).first()).toBeVisible();

  // Settings reads which copies hold decisions without opening one, and again after a reload.
  await open(page, "/settings#copy");
  const kept = page.locator("[data-kept-decisions]");
  await expect(kept).toHaveText("Made here, kept for the campus");
  await page.reload();
  await expect(kept).toHaveText("Made here, kept for the campus");
  await page.getByRole("button", { name: "Forget my decisions" }).click();
  await page.getByRole("button", { name: "Forget them" }).click();
  // Forgetting opens the copy, lets its search entries finish loading, then makes it again from the bundle.
  await expect(kept).toHaveText("None in this browser", { timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Forget my decisions" })).toBeDisabled();

  await open(page, "/today");
  await expect(needs).toHaveText(before);
});
