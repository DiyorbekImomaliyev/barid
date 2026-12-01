/**
 * Memory on the cards, on the visitor's own copy. A withdrawn approval keeps its history (approved, then withdrawn),
 * on Review, on Today and as the same two rows in Audit. The card states that need a note in force (kept quiet, two
 * notes, a review due) are drawn from built cards in the unit tests: a copy does not yet attach a note to its card,
 * so no action in the browser reaches them, and the last test says what a visitor sees instead.
 */
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { expect, open, test } from "./fixtures";

const CLASSROOMS = "C-zone_overcooled_unscheduled:LH-L1-Z4:20251221T0700";
const TITLE = /Classrooms 110–112/;

/** Approve on Review, then undo it there: the approval is withdrawn and kept. */
async function approveThenUndo(page: Page) {
  await open(page, `/findings/${encodeURIComponent(CLASSROOMS)}/review`);
  await page.getByRole("button", { name: /^Approve/ }).click();
  await expect(page.getByRole("status").filter({ hasText: "Approved" }).first()).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).first().click();
  await expect(page.getByRole("status").filter({ hasText: "Approval withdrawn" })).toBeVisible();
}

const axe = async (page: Page) =>
  (await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze()).violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ") ?? ""}`);

test.describe("Withdraw keeps the decision's history", () => {
  test("Review shows approved, then withdrawn, with who, when and why", async ({ page }) => {
    await approveThenUndo(page);
    const history = page.getByRole("list", { name: "History" });
    const rows = history.getByRole("listitem");
    await expect(rows).toHaveCount(2);
    await expect(rows.nth(0)).toContainText(/^Approved · .+ · \d{1,2} \w{3} \d{4}, \d{2}:\d{2}$/);
    await expect(rows.nth(1)).toContainText(/^Withdrawn · .+ · \d{1,2} \w{3} \d{4}, \d{2}:\d{2} · “.+”$/);
    expect(await axe(page)).toEqual([]);
  });

  test("Today lists the withdrawn card under All with the same history, and Audit has the same two rows", async ({ page }) => {
    await approveThenUndo(page);
    const review = await page.getByRole("list", { name: "History" }).getByRole("listitem").allTextContents();

    await page.getByRole("link", { name: "Today", exact: true }).first().click();
    await page.getByRole("radio", { name: /^All/ }).click();
    const row = page.getByRole("listitem").filter({ has: page.getByRole("link", { name: TITLE }) }).filter({ hasText: "Approval withdrawn" });
    await expect(row).toBeVisible();
    await expect(row.getByRole("list", { name: "History" }).getByRole("listitem")).toHaveText(review);
    expect(await axe(page)).toEqual([]);

    await page.getByRole("link", { name: "Audit", exact: true }).first().click();
    const approved = page.getByRole("listitem").filter({ hasText: /^Approved/ }).filter({ hasText: TITLE });
    const undone = page.getByRole("listitem").filter({ hasText: /^Undid an approval of/ }).filter({ hasText: TITLE });
    await expect(approved).toHaveCount(1);
    await expect(undone).toHaveCount(1);
    expect(await axe(page)).toEqual([]);
  });
});

test.describe("A note on the copy", () => {
  test("dismissing as expected use leaves no note id on screen, and the card has no memory panel to reopen", async ({ page }) => {
    await open(page, "/today?list=all");
    const card = page.locator(`article[data-card="${CLASSROOMS}"]`);
    await card.getByRole("button", { name: /^More actions/ }).click();
    await page.getByRole("menuitem", { name: "Dismiss…" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("radio", { name: /Expected use/ }).check();
    await dialog.getByRole("button", { name: "Dismiss finding" }).click();
    await dialog.getByRole("button", { name: "Add the note" }).click();
    await expect(dialog).toBeHidden();

    const row = page.getByRole("listitem").filter({ has: page.getByRole("link", { name: TITLE }) }).filter({ hasText: "Dismissed" });
    await expect(row).toBeVisible();
    await expect(page.locator("[data-memory]")).toHaveCount(0);
    expect(await page.locator("body").innerText()).not.toMatch(/\bF-web-/);
  });
});
