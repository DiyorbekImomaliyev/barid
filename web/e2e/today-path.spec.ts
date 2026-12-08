/**
 * The path a visitor walks first, on the store: Today lists the cards from their copy of the graph, Review shows the
 * evidence path and the query behind it, Approve changes the copy, and the Measured stage says what the data says.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { expect, open, test, READY_MS } from "./fixtures";

/** The Lecture Hall unit's card: four first-floor room groups cooled while empty and too cold, one cause. */
const CLASSROOMS = "C-zone_overcooled_unscheduled:LH-L1-Z1:20251217T0600";

/** The count a list's heading shows ("Decided 1"), or 0 when the list is not there. */
async function listed(page: Page, name: RegExp): Promise<number> {
  const heading = page.getByRole("heading", { name });
  return (await heading.count()) ? Number((await heading.textContent())?.replace(/\D/g, "")) : 0;
}

test.describe("Today and Review on the store", () => {
  test("Today lists the cards from the visitor's copy, with the store's two lines", async ({ page }) => {
    await open(page, "/today?list=all");
    const cards = page.locator("article[data-card]");
    await expect(cards.first()).toBeVisible();
    // "All" counts every card the store holds: the undecided ones drawn as cards, and those decided or kept quiet by a
    // note listed as rows under To apply and Decided.
    const total = Number((await page.getByRole("radio", { name: /^All/ }).textContent())?.replace(/\D/g, ""));
    expect(total).toBeGreaterThan(0);
    expect((await cards.count()) + (await listed(page, /^To apply/)) + (await listed(page, /^Decided/))).toBe(total);
    const first = cards.first();
    // A card in the list is its title, place, figure and actions; what approving does and the graph change are on Review.
    await expect(first.getByRole("list", { name: "What approving does" })).toHaveCount(0);
    await expect(page.locator("[data-copy]").first()).toContainText("Your copy");
  });

  test("Today → Review → Show why → Approve → Measured", async ({ page }) => {
    await open(page, "/today?list=all");
    await page.locator(`article[data-card="${CLASSROOMS}"]`).getByRole("link", { name: "Review" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Lecture Hall air unit 2");
    await expect(page.getByRole("list", { name: /^Why/ }).getByRole("listitem").first()).toContainText("Cooling plant");

    await page.getByRole("button", { name: "Show why" }).click();
    const why = page.getByRole("region", { name: "The query behind the path" });
    await expect(why).toContainText("MATCH (c:InboxItem {id: $card})");
    await expect(why.locator("[data-ms]")).toHaveText(/\d(\.\d)? ms/);
    await expect(why.getByRole("row")).not.toHaveCount(0);
    await expect(page.getByRole("list", { name: "What approving does" }).getByText(/^If you approve, work order /)).toBeVisible();
    await page.getByRole("button", { name: "Show the graph change" }).click();
    await expect(page.getByLabel("The graph change approving makes")).toContainText("+ Decision");

    await page.getByRole("button", { name: /^Approve/ }).click();
    await expect(page.getByRole("status").filter({ hasText: "Approved" }).first()).toBeVisible();
    // The card's own work order, as the inbox fixture names it.
    const shown = (JSON.parse(readFileSync(join(process.cwd(), "..", "tests", "agent", "fixtures", "inbox_campus.json"), "utf8")) as {
      cards: { id: string; work_order_shown: string }[];
    }).cards.find((c) => c.id === CLASSROOMS)?.work_order_shown;
    expect(shown).toMatch(/^WO-/);
    await expect(page.getByText(new RegExp(`work order ${shown ?? ""}`, "i")).first()).toBeVisible();

    await page.getByRole("tab", { name: "Measured" }).click();
    const measured = page.getByRole("tabpanel", { name: "Measured" });
    await expect(measured).toContainText("Not measured yet");
    await expect(measured).toContainText(/I1-outcome|Stop cooling classrooms that have no class/);
    await expect(measured).toContainText(/real chilled-water meters/);
    // The verdict's range is calibrated on the twin's no-fix units; the real-meter range is a separate line.
    await expect(measured).not.toContainText("Range calibrated on real meters");

    // The approval is on the copy: Today lists it under "To apply", with Undo.
    await page.getByRole("link", { name: "Today", exact: true }).first().click();
    await expect(page.getByRole("heading", { name: /To apply/ })).toBeVisible();
  });

  test("Dismiss asks for a reason, says it is final, and offers the scoped note for expected use", async ({ page }) => {
    await open(page, "/today?list=all");
    const card = page.locator(`article[data-card="${CLASSROOMS}"]`);
    await card.getByRole("button", { name: /^More actions/ }).click();
    await page.getByRole("menuitem", { name: "Dismiss…" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("A dismissal is final");
    await dialog.getByRole("radio", { name: /Expected use/ }).check();
    await dialog.getByRole("button", { name: "Dismiss finding" }).click();
    // The dismissal is applied on the copy first, which waits for the copy's search entries.
    await expect(dialog.getByRole("heading", { name: "Expect this use?" })).toBeVisible({ timeout: 20_000 });
    await expect(dialog).toContainText("LH-AHU-2");
    // The note names its rule in words, never by id.
    await expect(dialog).toContainText("Zone cooled below its setpoint while none of its rooms is scheduled");
    await expect(dialog).not.toContainText("zone_overcooled_unscheduled");
    await dialog.getByRole("button", { name: "Add the note" }).click();
    await expect(dialog).toBeHidden();
    await expect(card).toHaveCount(0);
  });

  test("Review with Show why open, and its Measured stage, have no axe violations", async ({ page }) => {
    await open(page, `/findings/${encodeURIComponent(CLASSROOMS)}/review`);
    await page.getByRole("button", { name: "Show why" }).click();
    await expect(page.getByRole("region", { name: "The query behind the path" })).toBeVisible();
    const axe = async () => (await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze()).violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ") ?? ""}`);
    expect(await axe()).toEqual([]);
    await page.getByRole("tab", { name: "Measured" }).click();
    await expect(page.getByRole("tabpanel", { name: "Measured" })).toContainText("real chilled-water meters");
    expect(await axe()).toEqual([]);
  });

  test("Today → Review → Show why → Approve → Measured → Explore 3D", async ({ page }) => {
    await open(page, "/today?list=all");
    await page.locator(`article[data-card="${CLASSROOMS}"]`).getByRole("link", { name: "Review" }).click();
    await page.getByRole("button", { name: "Show why" }).click();
    await expect(page.getByRole("region", { name: "The query behind the path" })).toBeVisible();
    await page.getByRole("button", { name: /^Approve/ }).click();
    await expect(page.getByRole("status").filter({ hasText: "Approved" }).first()).toBeVisible();
    await page.getByRole("tab", { name: "Measured" }).click();
    await expect(page.getByRole("tabpanel", { name: "Measured" })).toContainText("Not measured yet");

    // The card's place opens Explore on it, though it no longer needs anyone.
    await page.getByRole("navigation", { name: /^Where:/ }).first().getByRole("link").first().click();
    // The first visit to Explore loads its code and the 3D engine, so the scene may take a while.
    await expect(page.locator('canvas[aria-label*="Selected finding:"]')).toBeVisible({ timeout: READY_MS });
    await expect(page).toHaveURL(new RegExp(`finding=${encodeURIComponent(CLASSROOMS)}`));
  });
});
