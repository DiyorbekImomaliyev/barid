/**
 * An approved card's work order saves as a short Markdown file, from the approval's message, from Review, from the card's
 * row and from its Audit row: the work order, the site, what to do and who does it, the figure as rough as it is and
 * simulated, the approval and the hash of the ledger event that recorded it, and that Barid never controls equipment.
 */
import { readFileSync } from "node:fs";

import type { Locator, Page } from "@playwright/test";

import { expect, open, READY_MS, test } from "./fixtures";

/** The Lecture Hall unit's card: four first-floor room groups cooled while empty and too cold, one cause. */
const CLASSROOMS = "C-zone_overcooled_unscheduled:LH-L1-Z1:20251217T0600";
const HASH = /- Ledger event: E-\S+, hash sha256:[0-9a-f]{64}/;

/** Move to another screen inside the page, so the visitor's copy (and what was decided on it) stays. */
async function goTo(page: Page, route: string) {
  await page.evaluate((hash) => {
    window.location.hash = hash;
  }, route);
}

/** Click and read the file the page saves. */
async function saved(page: Page, control: Locator): Promise<{ name: string; text: string }> {
  const download = page.waitForEvent("download");
  await control.click();
  const file = await download;
  return { name: file.suggestedFilename(), text: readFileSync(await file.path(), "utf8") };
}

const toastAction = (page: Page) => page.locator('[aria-live="polite"]').getByRole("button", { name: "Download work order" });

test("campus: the work order saves from the approval, Review, the card's row and Audit, the same file each time", async ({ page }) => {
  await open(page, `/findings/${encodeURIComponent(CLASSROOMS)}/review`);
  await page.getByRole("button", { name: /^Approve/ }).click();
  await expect(page.getByRole("status").filter({ hasText: "Approved" }).first()).toBeVisible();

  const fromToast = await saved(page, toastAction(page));
  expect(fromToast.name).toMatch(/^WO-[0-9a-f]+\.md$/);
  const order = fromToast.name.replace(/\.md$/, "");
  const { text } = fromToast;
  expect(text.split("\n")[0]).toBe(`# Work order ${order}`);
  for (const line of ["- Site: QA-DOH Campus", `- Card id: ${CLASSROOMS}`, "Who does it: the site team.", "- Approved: ", ", by Facility manager"]) expect(text).toContain(line);
  expect(text).toMatch(/^- Electricity: .+ kWh .+(measured|a rough estimate), simulated/m);
  expect(text).toMatch(HASH);
  expect(text.trimEnd().split("\n").at(-1)).toBe("Barid never controls equipment: a person applies this work order on site.");

  const fromReview = await saved(page, page.getByRole("complementary", { name: "Decide" }).getByRole("button", { name: "Download work order" }));
  expect(fromReview).toEqual(fromToast);

  await goTo(page, "/today");
  const row = page.locator("li").filter({ hasText: `work order ${order}` });
  expect(await saved(page, row.getByRole("button", { name: "Download work order" }))).toEqual(fromToast);

  await goTo(page, "/audit");
  const approval = page.locator("li[data-event]").first();
  await expect(approval).toContainText("Approved");
  const fromAudit = await saved(page, approval.getByRole("button", { name: "Download work order" }));
  expect(fromAudit).toEqual(fromToast);
  await approval.getByRole("button", { name: "Show record" }).click();
  await expect(approval).toContainText(/sha256:[0-9a-f]{64}/);
  const hash = /hash (sha256:[0-9a-f]{64})/.exec(fromAudit.text)?.[1] ?? "";
  await expect(approval.getByText(hash, { exact: true })).toBeVisible();
});

test("hotel: approving on Tonight offers the work order, for the hotel", async ({ page }) => {
  await open(page, "/tonight");
  await expect(page.locator("#root")).toHaveAttribute("data-copy", "confirmed", { timeout: READY_MS });
  const card = page.locator("article[data-card]").first();
  const title = (await card.locator("h3").textContent()) ?? "";
  await card.getByRole("button", { name: "Approve" }).click();
  const { name, text } = await saved(page, toastAction(page));
  expect(name).toMatch(/^WO-[0-9a-f]+\.md$/);
  expect(text).toContain("- Site: Hotel tower");
  expect(text).toContain(`- Card: ${title}`);
  expect(text).toContain(", by Chief engineer");
  expect(text).toMatch(HASH);
  expect(text).toContain("Barid never controls equipment");
  const row = page.locator("[data-decided]").filter({ hasText: title });
  expect((await saved(page, row.getByRole("button", { name: "Download work order" }))).name).toBe(name);
});
