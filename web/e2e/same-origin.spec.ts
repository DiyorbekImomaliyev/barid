import { CAMPUS_PLACES, expect, HOTEL_PLACES, open, READY_MS, test } from "./fixtures";

/**
 * Nothing leaves the device. The fixture fails every test on a request to another origin, from the page, its workers
 * or the service worker; this spec walks every page of both sites with the service worker running and does what sends
 * the most: search, a query chip, Ask Barid's recorded answers and an approval. The page's content security policy
 * would refuse such a request too, and the fixture fails on the console error that refusal writes.
 */
test.use({ serviceWorkers: "allow" });

test.beforeEach(() => {
  test.skip(test.info().project.name !== "desktop", "One run is enough: the requests are the same on every project.");
});

const CARD = "C-zone_overcooled_unscheduled:ENG-L1-Z1:20251221T0700";

test("campus: every page, search, a chip, a recorded answer and an approval ask this origin only", async ({ page }) => {
  for (const route of [...CAMPUS_PLACES, "/portfolio", "/live"]) await open(page, route);

  await open(page, `/findings/${encodeURIComponent(CARD)}/review`);
  await page.getByRole("button", { name: /^Query behind / }).first().click();
  await expect(page.getByRole("dialog", { name: /^Query: / })).toContainText(/\d+ rows?/);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /^Approve/ }).click();
  await expect(page.getByRole("status").filter({ hasText: "Approved" }).first()).toBeVisible();

  await page.getByRole("button", { name: "Ask Barid" }).click();
  const dock = page.locator('aside[aria-label="Ask Barid"]');
  await dock.locator('[data-question="flagship"]').click();
  await expect(dock.locator("[data-lead]")).toContainText("Lecture Hall");
  await dock.locator("[data-ask-search]").fill("LH-AHU-1");
  await expect(dock.locator('[data-hit="LH-AHU-1"]')).toBeVisible({ timeout: 20_000 });
});

test("hotel: every page and a chip ask this origin only", async ({ page }) => {
  for (const route of HOTEL_PLACES) await open(page, route);
  const card = page.locator("article[data-card]").first();
  await open(page, "/tonight");
  // The chip runs its query on the copy, which opens after the first view is drawn.
  await expect(page.locator("#root")).toHaveAttribute("data-copy", "confirmed", { timeout: READY_MS });
  await card.getByRole("link", { name: "Review" }).click();
  // Review's own chip, once Review is on screen: Tonight has chips of its own.
  await expect(page).toHaveURL(/\/review/);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.getByRole("button", { name: /^Query behind / }).first().click();
  await expect(page.getByRole("dialog", { name: /^Query: / })).toContainText(/\d+ rows?/);
});
