import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { collect, disagreements } from "./facts";
import { expect, open, test } from "./fixtures";

/**
 * Ask Barid from the top bar: the recorded answers replay with their work shown, and on both sites the graph is searched
 * and read around a node on the visitor's copy, with no model called.
 */

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

async function axe(page: Page) {
  const results = await new AxeBuilder({ page }).include('aside[aria-label="Ask Barid"]').withTags(TAGS).analyze();
  return results.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.id} (${v.impact ?? ""}): ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`);
}

const dockOf = (page: Page) => page.locator('aside[aria-label="Ask Barid"]');

async function openAsk(page: Page, route: string) {
  await open(page, route);
  await page.getByRole("button", { name: "Ask Barid" }).click();
  const dock = dockOf(page);
  await expect(dock.getByRole("heading", { name: "Questions", exact: true })).toBeVisible();
  return dock;
}

test.describe("Ask Barid on the campus", () => {
  test("a recorded answer replays with its card, its evidence and its work, and a step runs again on the copy", async ({ page }) => {
    const dock = await openAsk(page, "/today");
    await expect(dock.locator("[data-question]")).toHaveCount(6);
    expect(await axe(page)).toEqual([]);

    await dock.locator('[data-question="flagship"]').click();
    await expect(dock.locator("[data-lead]")).toContainText("Lecture Hall");
    const recorded = dock.locator("[data-recorded]");
    await expect(recorded).toContainText("recorded answer");
    await expect(recorded).toContainText("Claude Opus 5.5");
    await expect(recorded).toContainText("qa-doh-campus-2025.rl");
    await expect(recorded).toContainText("data to 31 Dec 2025");
    const card = dock.locator("article[data-card]").first();
    await expect(card).toBeVisible({ timeout: 15_000 });
    await expect(card.getByRole("link", { name: "Review" })).toHaveAttribute("href", /\/findings\/.+\/review/);
    await expect(dock.locator("[data-usage]")).toContainText("AI cost $0.47");

    await dock.getByRole("button", { name: /^Evidence · \d+ checks$/ }).click();
    await dock.getByRole("button", { name: /^Show your work · 14 steps/ }).click();
    const steps = dock.locator("li[data-step]");
    await expect(steps).toHaveCount(14);
    await expect(dock.locator('li[data-decision="deny"]')).toHaveCount(0);

    const step = dock.locator('li[data-step="4"]');
    await dock.locator('li[data-step="4"] > button').click();
    await expect(step).toContainText("Allowed");
    await step.getByRole("button", { name: "Run on your copy" }).click();
    const comparison = step.locator("[data-comparison]");
    await expect(comparison).toBeVisible({ timeout: 15_000 });
    // The copy holds data to 31 Oct 2026 and the recording read the 2025 store: the panel says so instead of failing.
    await expect(comparison).toHaveAttribute("data-comparison", /^(same|later)$/);
    if ((await comparison.getAttribute("data-comparison")) === "later") await expect(comparison).toContainText("Your copy holds data to 31 Oct 2026");
    await step.getByRole("button", { name: "Cypher" }).click();
    await expect(step.locator("pre").first()).toContainText("MATCH");

    // The panel's own copy keeps to the product's words; the recorded words are quotes.
    expect(disagreements([await collect(page, "Ask Barid, flagship")])).toEqual([]);
    expect(await axe(page)).toEqual([]);
  });

  test("search finds a unit in under 100 ms and opens what it affects and days like this", async ({ page }) => {
    const dock = await openAsk(page, "/today");
    // A person types: the first keystrokes also plan the statement, and the claim is per keystroke after that.
    await dock.locator("[data-ask-search]").fill("LH-AHU");
    const line = dock.locator("[data-search-ms]");
    await expect(line).toBeVisible({ timeout: 15_000 });
    const first = await line.getAttribute("data-search-ms");
    await dock.locator("[data-ask-search]").fill("LH-AHU-1");
    await expect(line).not.toHaveAttribute("data-search-ms", first ?? "");
    const hit = dock.locator('[data-hit="LH-AHU-1"]');
    await expect(hit).toBeVisible({ timeout: 15_000 });
    // Relate searched the copy: the line says how, and the chip holds the one statement that did it.
    await expect(line).toContainText("Full-text + vector, fused in Relate");
    expect(Number(await line.getAttribute("data-search-ms"))).toBeLessThan(100);
    const trigger = dock.getByRole("button", { name: /^Query behind search/ });
    await trigger.click();
    const chip = page.getByRole("dialog", { name: "Query: Search" });
    await chip.getByRole("tab", { name: "Cypher" }).click();
    await expect(chip.locator("pre")).toContainText("SEARCH e IN (FULLTEXT INDEX search_entry_text");
    await expect(chip.locator("pre")).toContainText("SEARCH e IN (VECTOR INDEX search_entry_embedding");
    // Escape would close the panel too; the chip toggles.
    await trigger.click();
    await expect(chip).toBeHidden();
    expect(await axe(page)).toEqual([]);

    await hit.click();
    const affected = dock.locator('section[data-section="affected"]');
    await expect(affected.locator("[data-ring]").first()).toBeVisible({ timeout: 15_000 });
    await expect(affected).toContainText("Serves it");
    await expect(affected).toContainText("Feeds");
    await expect(affected.getByRole("link", { name: "Open in Connections" })).toHaveAttribute("href", /view=connections&node=LH-AHU-1/);

    const days = dock.locator('section[data-section="days"] a[data-day]');
    await expect(days).toHaveCount(7, { timeout: 15_000 });
    await expect(days.first()).toContainText("This day");
    for (const href of await days.evaluateAll((as) => as.map((a) => a.getAttribute("href") ?? ""))) {
      expect(href).toMatch(/\/charts\?building=QA-DOH-LH&day=\d{4}-\d{2}-\d{2}$/);
    }
    expect(await axe(page)).toEqual([]);

    await dock.getByRole("button", { name: "Back" }).click();
    await expect(hit).toBeVisible();
  });

  test("Enter in the top bar's search opens the results in the panel", async ({ page, isMobile }) => {
    test.skip(isMobile, "The top bar's search is a desktop control.");
    await open(page, "/savings");
    await page.locator("#global-search").fill("library second floor");
    await page.locator("#global-search").press("Enter");
    const dock = dockOf(page);
    await expect(dock.locator("[data-ask-search]")).toHaveValue("library second floor");
    await expect(dock.locator("[data-hit]").first()).toBeVisible({ timeout: 15_000 });
  });

  test("on Review, the panel opens on the card in view", async ({ page }) => {
    await open(page, "/today");
    await page.locator('a[href*="/review"]').first().click();
    await expect(page).toHaveURL(/\/review/);
    await expect(page.locator("#root")).toHaveAttribute("data-ready", "true");
    await page.getByRole("button", { name: "Ask Barid" }).click();
    const dock = dockOf(page);
    const subject = dock.locator("article[data-subject]");
    await expect(subject).toBeVisible({ timeout: 15_000 });
    await expect(subject.locator("article[data-card]")).toBeVisible();
    await expect(subject.locator('section[data-section="affected"] [data-ring]').first()).toBeVisible({ timeout: 15_000 });
    await expect(dock.locator("[data-question]")).toHaveCount(6);
  });

  test("Explore's Ask Barid tab is the same panel", async ({ page }) => {
    await open(page, "/explore?tab=agent");
    await expect(page.locator("[data-question]")).toHaveCount(6, { timeout: 15_000 });
    await expect(dockOf(page)).toHaveCount(0);
  });
});

test.describe("Ask Barid on the hotel", () => {
  test("no answers are recorded yet; the graph is searched and read without a model", async ({ page }) => {
    const dock = await openAsk(page, "/tonight");
    await expect(dock).toContainText("Hotel");
    await expect(dock.locator("[data-no-answers]")).toContainText("No answers are recorded for the hotel yet");
    await expect(dock.locator("[data-question]")).toHaveCount(0);
    await expect(dock).not.toContainText("The hotel is a sample");
    expect(await axe(page)).toEqual([]);

    await dock.locator("[data-ask-search]").fill("pool");
    const hit = dock.locator('[data-hit="HTL-AHU-POOL"]');
    await expect(hit).toBeVisible({ timeout: 20_000 });
    await hit.click();
    const affected = dock.locator('section[data-section="affected"]');
    await expect(affected.locator("[data-ring]").first()).toBeVisible({ timeout: 15_000 });
    await expect(affected).toContainText("Indoor pool and spa");
    const days = dock.locator('section[data-section="days"] a[data-day]');
    await expect(days.first()).toBeVisible({ timeout: 15_000 });
    expect(await days.count()).toBeGreaterThanOrEqual(4);
    expect(await axe(page)).toEqual([]);
  });
});
