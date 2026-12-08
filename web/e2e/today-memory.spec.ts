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
    // The history is read from Audit's rows once the withdrawal is on them: wait for both rows before reading them.
    const history = page.getByRole("list", { name: "History" }).getByRole("listitem");
    await expect(history).toHaveCount(2);
    const review = await history.allTextContents();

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

/**
 * The card the campus store ships kept quiet: an energy manager's expectation on the Library cooling station (its heat
 * exchanger is booked for cleaning). The tests act on it as a visitor does. Once a note command runs on the copy, memory
 * reads the notes as of today: a note whose review day has passed no longer keeps its card quiet, it asks "Still true?".
 */
const QUIET = "C-ets_low_delta_t:ETS-LIB:20260614T0700";
const NOTE = /“The Library heat exchanger is fouled/;

const quiet = (page: Page) => page.getByRole("region", { name: "Kept quiet by a note" });
const held = (page: Page) => page.getByRole("region", { name: /^(Kept quiet by a note|Review due)$/ });
const disagree = (page: Page) => page.getByRole("region", { name: "Two notes disagree" });
const card = (page: Page) => page.locator(`article[data-card="${QUIET}"]`);

async function viewAs(page: Page, role: string) {
  await page.getByRole("button", { name: /current view\. Change view$/ }).click();
  await page.getByRole("menuitem", { name: new RegExp(`^${role}`) }).click();
  // Only the hash changes: the page, and the role chosen on it, stay.
  await open(page, "/today?list=all");
}

test.describe("A note keeps a card quiet, on the visitor's copy", () => {
  test("the quiet card says who, when, why and until; Reopen and Undo move it", async ({ page }) => {
    await open(page, "/today?list=all");
    await expect(card(page)).toHaveCount(0);
    await expect(quiet(page)).toHaveCount(1);
    await expect(quiet(page)).toContainText("Kept quiet");
    await expect(quiet(page)).toContainText(/Expected · Energy manager · \d{1,2} \w{3} \d{4}/);
    await expect(quiet(page)).toContainText(NOTE);
    await expect(quiet(page)).toContainText(/(Review on|Until) \d{1,2} \w{3} \d{4}/);
    expect(await page.locator("body").innerText()).not.toMatch(/\bF-expect-|Kept quiet by note/);
    expect(await axe(page)).toEqual([]);

    await quiet(page).getByRole("button", { name: "Reopen" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Reopened. It is back in Needs you." })).toBeVisible();
    await expect(quiet(page)).toHaveCount(0);
    await expect(card(page)).toBeVisible();

    // Undo says the note again, as it was: its review day has passed, so it asks "Still true?" on the card.
    await page.getByRole("status").getByRole("button", { name: "Undo" }).last().click();
    await expect(held(page).filter({ hasText: NOTE })).toHaveCount(1);
  });

  test("another role's real fault disagrees with the note said again; keeping one retracts the other", async ({ page }) => {
    await open(page, "/today?list=all");
    // The facility manager says the energy manager's note is wrong: a real fault. The note's review day has passed, so
    // memory now asks "Still true?" of both notes.
    await quiet(page).getByRole("button", { name: "Say this is a real fault" }).click();
    const library = held(page).filter({ hasText: NOTE });
    await expect(library).toContainText("Real fault · Facility manager");
    // The energy manager says yes, still true: the note is said again and keeps the card quiet, against the real fault.
    await viewAs(page, "Energy manager");
    await library.getByRole("listitem").filter({ hasText: /Expected · Energy manager/ }).getByRole("button", { name: "Yes, keep quiet" }).click();
    await expect(disagree(page)).toHaveCount(1);
    await expect(card(page)).toBeVisible();
    await expect(disagree(page).getByRole("listitem")).toHaveCount(2);
    await expect(disagree(page)).toContainText("Facility manager");
    await expect(disagree(page)).toContainText("Energy manager");
    await expect(disagree(page)).toContainText("“This is a real fault.”");
    expect(await axe(page)).toEqual([]);

    await disagree(page).getByRole("button", { name: "Keep the note by Energy manager" }).click();
    await expect(disagree(page)).toHaveCount(0);
    await expect(quiet(page).filter({ hasText: NOTE })).toContainText("Energy manager");
    await expect(card(page)).toHaveCount(0);
  });

  test("the same role's real fault replaces the note and the card reopens", async ({ page }) => {
    await open(page, "/today?list=all");
    await viewAs(page, "Energy manager");
    await quiet(page).getByRole("button", { name: "Say this is a real fault" }).click();
    await expect(held(page).filter({ hasText: NOTE })).toHaveCount(0);
    await expect(disagree(page)).toHaveCount(0);
    await expect(card(page)).toBeVisible();
  });
});
