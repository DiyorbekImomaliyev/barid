/**
 * Today and Review show the cards as the store writes them: what is still running leads, what has ended waits under
 * "All", each card says where its fault stands, the figure reads right in each case, and the page says once what
 * approving does. Every count is read from the page, never typed.
 */
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { expect, open, test } from "./fixtures";

const tabCount = async (page: Page, name: RegExp) => Number((await page.getByRole("radio", { name }).textContent())?.replace(/\D/g, ""));

const axe = async (page: Page) =>
  (await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze()).violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ") ?? ""}`);

test.describe("Today: running first, ended behind it", () => {
  test("Needs you lists only running faults; its count is the tab's and the sidebar badge's", async ({ page }) => {
    await open(page, "/today");
    const cards = page.locator("article[data-card]");
    await expect(cards.first()).toBeVisible();
    const needs = await tabCount(page, /^Needs you/);
    expect(needs).toBeGreaterThan(0);
    expect(await cards.count()).toBe(needs);
    expect(await page.locator('article[data-card][data-running="false"]').count()).toBe(0);
    for (const text of await cards.locator("header").allTextContents()) expect(text).toMatch(/Running since \d{1,2} \w+ \d{4}/);
    // The rail is a menu on the phone; its badge is read where the rail shows.
    if (test.info().project.name === "desktop") await expect(page.getByRole("navigation", { name: "Main" }).locator("[data-count]").first()).toHaveAttribute("data-count", String(needs));
  });

  test("All lists open cards first, then ended ones, each saying where it stands", async ({ page }) => {
    await open(page, "/today?list=all");
    const cards = page.locator("article[data-card]");
    await expect(cards.first()).toBeVisible();
    const total = await tabCount(page, /^All/);
    const needs = await tabCount(page, /^Needs you/);
    // All counts every card; one decided, or kept quiet by a note, is a row under To apply or Decided, not a card here.
    const rows = async (name: RegExp) => ((await page.getByRole("heading", { name }).count()) ? Number((await page.getByRole("heading", { name }).textContent())?.replace(/\D/g, "")) : 0);
    expect(await cards.count()).toBe(total - (await rows(/^To apply/)) - (await rows(/^Decided/)));
    // The quiet one says why.
    if (await rows(/^Decided/)) await expect(page.getByRole("region", { name: "Kept quiet by a note" }).first()).toBeVisible();
    const running = await cards.evaluateAll((els) => els.map((e) => e.getAttribute("data-running") === "true"));
    expect(running.slice(0, needs).every(Boolean)).toBe(true);
    expect(running.slice(needs).some(Boolean)).toBe(false);
    const ended = cards.nth(needs);
    await expect(ended.locator("header")).toContainText(/Ended \d{1,2} \w+ \d{4}/);
    await expect(page.getByRole("heading", { name: /^Ended/ })).toBeVisible();
  });

  test("approving changes nothing in the building: Review says so once, and Today's list does not repeat it", async ({ page }) => {
    // Today's first view is the cards; the sentence lives once on Review, beside Approve.
    await open(page, "/today?list=all");
    await expect(page.locator("article[data-card]").first()).toBeVisible();
    await expect(page.getByText("Barid never touches equipment")).toHaveCount(0);
    await page.locator("article[data-card]").first().getByRole("link", { name: "Review" }).click();
    await expect(page.getByText("Barid never touches equipment")).toHaveCount(1);
  });

  test("a figure reads right in each case: a year, while it ran, or no estimate; never 0 kWh", async ({ page }) => {
    await open(page, "/today?list=all");
    const cards = page.locator("article[data-card]");
    await expect(cards.first()).toBeVisible();
    const rows = await cards.evaluateAll((els) =>
      els.map((e) => ({
        running: e.getAttribute("data-running") === "true",
        text: (e.querySelector("[data-headline]")?.textContent ?? "").replace(/\s+/g, " "),
        all: e.textContent.replace(/\s+/g, " "),
      })),
    );
    for (const r of rows) {
      expect(r.all).not.toMatch(/(^|[^\d,.])0 kWh/);
      if (r.all.includes("No saving estimated")) continue;
      expect(r.text).toMatch(r.running ? /kWh a year/ : /kWh while it ran/);
    }
    expect(rows.some((r) => r.running && r.text.includes("kWh a year"))).toBe(true);
    expect(rows.some((r) => !r.running && r.text.includes("kWh while it ran"))).toBe(true);
    const none = cards.filter({ hasText: "No saving estimated" });
    if (await none.count()) {
      await none.first().getByRole("button", { name: "About this figure" }).click();
      await expect(page.getByRole("dialog").filter({ visible: true }).first()).toBeVisible();
    }
  });

  test("with no running fault, Needs you says so in one line and links to All", async ({ page }) => {
    await open(page, "/today");
    await expect(page.locator("article[data-card]").first()).toBeVisible();
    // Dismiss every running card on the copy; the list then points at All.
    for (let left = await page.locator("article[data-card]").count(); left > 0; left--) {
      await page.locator("article[data-card]").first().getByRole("button", { name: /^More actions/ }).click();
      await page.getByRole("menuitem", { name: "Dismiss…" }).click();
      const dialog = page.getByRole("dialog");
      await dialog.getByRole("radio", { name: /Already fixed/ }).check();
      await dialog.getByRole("button", { name: "Dismiss finding" }).click();
      await expect(dialog).toBeHidden();
    }
    await expect(page.getByText("Nothing is running that needs you")).toBeVisible();
    await page.getByRole("button", { name: "See all" }).click();
    await expect(page).toHaveURL(/list=all/);
    await expect(page.locator("article[data-card]").first()).toBeVisible();
  });

  test("an ended card opens on Review with its own wording, and the line on approving", async ({ page }) => {
    await open(page, "/today?list=all");
    const cards = page.locator("article[data-card]");
    await expect(cards.first()).toBeVisible();
    const ended = page.locator('article[data-card][data-running="false"]').first();
    const figure = (await ended.locator("[data-headline]").textContent()) ?? "";
    await ended.getByRole("link", { name: "Review" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText(/Ended \d{1,2} \w+ \d{4}/).first()).toBeVisible();
    if (!figure.includes("No saving estimated")) await expect(page.locator("[data-headline]").first()).toContainText("while it ran");
    await expect(page.getByText("Barid never touches equipment")).toHaveCount(1);
    await expect(page.getByRole("list", { name: "What approving does" }).getByRole("listitem")).toHaveCount(1);
  });

  test("Today, Needs you and All, has no axe violations", async ({ page }) => {
    await open(page, "/today");
    await expect(page.locator("article[data-card]").first()).toBeVisible();
    expect(await axe(page)).toEqual([]);
    await open(page, "/today?list=all");
    await expect(page.locator("article[data-card]").first()).toBeVisible();
    expect(await axe(page)).toEqual([]);
  });
});
