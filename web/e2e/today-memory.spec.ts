/**
 * Memory on the cards, on the visitor's own copy. A withdrawn approval puts the card back in Needs you, to be decided
 * again, and keeps its history (approved, then withdrawn) on Review, on Today and as the same two rows in Audit. A note written on the copy keeps the next card like it quiet
 * (memory's verdict runs on the copy after each note command), can be reopened with Undo, and a second role can
 * disagree. A review that has come due needs a note stored with a past review day, which a visitor cannot write, so it
 * is checked against Python's output in the parity test and drawn from built cards in the unit tests.
 */
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { expect, open, test } from "./fixtures";

/** A message with Undo stays 10 s, unless the machine asks for reduced motion (80 ms). */
test.use({ reducedMotion: "no-preference" });

const CLASSROOMS = "C-zone_overcooled_unscheduled:ENG-L1-Z1:20251221T0700";
const TITLE = /Chemistry laboratory/;

/** Approve on Review, then undo it there: the approval is withdrawn and kept. */
async function approveThenUndo(page: Page) {
  await open(page, `/findings/${encodeURIComponent(CLASSROOMS)}/review`);
  await page.getByRole("button", { name: /^Approve/ }).click();
  await expect(page.getByRole("status").filter({ hasText: "Approved" }).first()).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).first().click();
  await expect(page.getByRole("status").filter({ hasText: "Approval withdrawn" }).first()).toBeVisible();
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

  test("Review offers the decision again, and approving again counts once", async ({ page }) => {
    await approveThenUndo(page);
    await expect(page.getByRole("region", { name: "Approval withdrawn" })).toBeVisible();
    await page.getByRole("button", { name: /^Approve/ }).click();
    await expect(page.getByRole("button", { name: "Undo" }).first()).toBeVisible();
    await expect(page.getByRole("region", { name: "Approval withdrawn" })).toHaveCount(0);
    await open(page, "/audit");
    await expect(page.getByRole("listitem").filter({ hasText: /^Approved/ }).filter({ hasText: TITLE })).toHaveCount(2);
  });

  test("Today shows the card back to be decided, with the same history, and Audit has the same two rows", async ({ page }) => {
    await approveThenUndo(page);
    const review = await page.getByRole("list", { name: "History" }).getByRole("listitem").allTextContents();

    await page.getByRole("link", { name: "Today", exact: true }).first().click();
    await page.getByRole("radio", { name: /^All/ }).click();
    const card = page.locator(`article[data-card="${CLASSROOMS}"]`);
    await expect(card.getByRole("region", { name: "Approval withdrawn" })).toBeVisible();
    await expect(card.getByRole("list", { name: "History" }).getByRole("listitem")).toHaveText(review);
    await expect(card.getByRole("link", { name: "Review" })).toBeVisible();
    expect(await axe(page)).toEqual([]);

    await open(page, "/audit");
    const approved = page.getByRole("listitem").filter({ hasText: /^Approved/ }).filter({ hasText: TITLE });
    const undone = page.getByRole("listitem").filter({ hasText: /^Undid an approval of/ }).filter({ hasText: TITLE });
    await expect(approved).toHaveCount(1);
    await expect(undone).toHaveCount(1);
    expect(await axe(page)).toEqual([]);
  });
});

/** The card that shares the classrooms' zone and rule: a dismissal as expected use keeps it quiet. */
const NEXT = "C-zone_overcooled_unscheduled:ENG-L1-Z1:20241216T0600";

/** Dismiss the classrooms as expected use and add the note. */
async function expectUse(page: Page) {
  await open(page, "/today?list=all");
  await page.locator(`article[data-card="${CLASSROOMS}"]`).getByRole("button", { name: /^More actions/ }).click();
  await page.getByRole("menuitem", { name: "Dismiss…" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("radio", { name: /Expected use/ }).check();
  await dialog.getByRole("button", { name: "Dismiss finding" }).click();
  await dialog.getByRole("button", { name: "Add the note" }).click();
  await expect(dialog).toBeHidden();
}

const quiet = (page: Page) => page.getByRole("region", { name: "Kept quiet by a note" });
const disagree = (page: Page) => page.getByRole("region", { name: "Two notes disagree" });
const nextCard = (page: Page) => page.locator(`article[data-card="${NEXT}"]`);

async function viewAs(page: Page, role: string) {
  await page.getByRole("button", { name: /current view\. Change view$/ }).click();
  await page.getByRole("menuitem", { name: new RegExp(`^${role}`) }).click();
  // Only the hash changes: the page, and the role chosen on it, stay.
  await open(page, "/today?list=all");
}

test.describe("A note on the copy keeps the next card quiet", () => {
  test("dismissing as expected use keeps the next card like it quiet, with who, when, why and until; Reopen and Undo move it", async ({ page }) => {
    await expectUse(page);
    await expect(nextCard(page)).toHaveCount(0);
    await expect(quiet(page)).toHaveCount(1);
    await expect(quiet(page)).toContainText("Kept quiet");
    await expect(quiet(page)).toContainText(/Expected · Facility manager · \d{1,2} \w{3} \d{4}/);
    await expect(quiet(page)).toContainText(/“Expected use: .+”/);
    await expect(quiet(page)).toContainText(/Review on \d{1,2} \w{3} \d{4}/);
    expect(await page.locator("body").innerText()).not.toMatch(/\bF-web-|Kept quiet by note/);
    expect(await axe(page)).toEqual([]);

    await quiet(page).getByRole("button", { name: "Reopen" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Reopened. It is back in Needs you." })).toBeVisible();
    await expect(quiet(page)).toHaveCount(0);
    await expect(nextCard(page)).toBeVisible();

    // Undo says the note again: the card is quiet as before.
    await page.getByRole("status").getByRole("button", { name: "Undo" }).last().click();
    await expect(nextCard(page)).toHaveCount(0);
    await expect(quiet(page)).toContainText(/“Expected use: .+”/);
  });

  test("another role's real fault disagrees with the note; keeping one retracts the other", async ({ page }) => {
    await expectUse(page);
    await viewAs(page, "Energy manager");
    await quiet(page).getByRole("button", { name: "Say this is a real fault" }).click();
    await expect(disagree(page)).toHaveCount(1);
    await expect(nextCard(page)).toBeVisible();
    await expect(disagree(page).getByRole("listitem")).toHaveCount(2);
    await expect(disagree(page)).toContainText("Facility manager");
    await expect(disagree(page)).toContainText("Energy manager");
    await expect(disagree(page)).toContainText("“This is a real fault.”");
    expect(await axe(page)).toEqual([]);

    await disagree(page).getByRole("button", { name: "Keep the note by Facility manager" }).click();
    await expect(disagree(page)).toHaveCount(0);
    await expect(quiet(page)).toContainText("Facility manager");
    await expect(nextCard(page)).toHaveCount(0);
  });

  test("the same role's real fault replaces the note and the card reopens", async ({ page }) => {
    await expectUse(page);
    await quiet(page).getByRole("button", { name: "Say this is a real fault" }).click();
    await expect(quiet(page)).toHaveCount(0);
    await expect(disagree(page)).toHaveCount(0);
    await expect(nextCard(page)).toBeVisible();
  });
});
