/**
 * Audit reads the ledger of the visitor's own copy: a decision made on the store is listed first, the chain is proved
 * in the browser, and an undo shows beside the approval it undoes. No fixture is read, so no "Sample" pill shows.
 */
import AxeBuilder from "@axe-core/playwright";

import type { Page } from "@playwright/test";

import { expect, open, test } from "./fixtures";

/** Move to another screen inside the page, so the visitor's copy (and what was decided on it) stays. */
async function goTo(page: Page, route: string) {
  await page.evaluate((hash) => {
    window.location.hash = hash;
  }, route);
}

/** The classroom card: the standby on two first-floor Lecture Hall room groups that stopped holding. */
const CLASSROOMS = "C-zone_overcooled_unscheduled:LH-L1-Z4:20251221T0700";

test.describe("Audit on the store", () => {
  test("approve on the store → Audit lists it first → Verify passes → undo → both rows show", async ({ page }) => {
    await open(page, "/today");
    await page.locator(`article[data-card="${CLASSROOMS}"]`).getByRole("link", { name: "Review" }).click();
    await page.getByRole("button", { name: /^Approve/ }).click();
    await expect(page.getByRole("status").filter({ hasText: "Approved" }).first()).toBeVisible();

    await goTo(page, "/audit");
    const rows = page.locator("li[data-event]");
    await expect(rows).toHaveCount(1);
    await expect(rows.first()).toContainText("Approved");
    await expect(rows.first()).toContainText("Facility manager");
    await expect(rows.first().getByRole("link")).toHaveAttribute("href", new RegExp(`/findings/${encodeURIComponent(CLASSROOMS)}/review`));
    await expect(page.getByRole("main").getByTestId("sample-pill")).toHaveCount(0);

    await rows.first().getByRole("button", { name: "Show record" }).click();
    await expect(rows.first().getByText("sha256:").first()).toBeVisible();

    await page.getByRole("button", { name: "Verify" }).click();
    const verdict = page.getByRole("status").filter({ hasText: "hold together" });
    await expect(verdict).toContainText("events hold together");
    await expect(verdict).toContainText("after the published head");
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    // Undo it on Today; both rows are in the log, the approval marked undone.
    await goTo(page, "/today");
    await page.getByRole("button", { name: "Undo" }).first().click();
    await goTo(page, "/audit");
    await expect(rows).toHaveCount(2);
    await expect(rows.nth(0)).toContainText("Undid an approval of");
    await expect(rows.nth(1)).toContainText("Approved");
    await expect(rows.nth(1)).toContainText("Undone");
    await page.getByRole("button", { name: "Verify" }).click();
    await expect(page.getByRole("status").filter({ hasText: "hold together" })).toContainText("2 events after the published head");
  });

  test("the download is the ledger, one line per event, with the check's result", async ({ page }) => {
    await open(page, "/audit");
    await expect(page.getByRole("heading", { name: "No decisions yet" })).toBeVisible();
    const saved = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download record" }).click();
    const file = await saved;
    expect(file.suggestedFilename()).toMatch(/^barid-ledger-QA-DOH-\d+\.jsonl$/);
    const path = await file.path();
    const lines = (await import("node:fs")).readFileSync(path, "utf8").trimEnd().split("\n");
    expect(JSON.parse(lines[0] ?? "")).toMatchObject({ barid_ledger: 1, verification: { ok: true } });
    expect(lines.length).toBeGreaterThan(40);
  });

  test("shows what the store holds of grades, and no sample", async ({ page }) => {
    await open(page, "/audit");
    await expect(page.getByText(/Nothing is graded yet/)).toBeVisible();
    await expect(page.getByRole("main").getByTestId("sample-pill")).toHaveCount(0);
  });

  test("the hotel has no decisions yet", async ({ page }) => {
    await open(page, "/audit?site=hotel");
    await expect(page.getByRole("heading", { name: "No decisions yet" })).toBeVisible();
    await expect(page.getByRole("main").getByTestId("sample-pill")).toHaveCount(0);
  });
});
