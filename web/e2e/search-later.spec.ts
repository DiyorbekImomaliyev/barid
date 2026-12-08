/**
 * The search entries (61 % of the hotel's graph, vectors and all) load after the first screen is ready, and search waits
 * for them: it says it is preparing, then answers.
 */
import { expect, open, READY_MS, test } from "./fixtures";

test.describe("search entries load after the first screen", () => {
  test.beforeEach(() => {
    test.skip(test.info().project.name !== "desktop", "One run is enough: the loading order is the same on every project.");
  });

  test("Tonight is ready without them, and a search waits for them instead of answering from a copy without them", async ({ page }) => {
    // The page's idle moments never come, so the entries load only when a search asks for them: the first screen
    // cannot be ready because they are in, and the search below starts before they are.
    await page.addInitScript(() => {
      window.requestIdleCallback = () => 0;
    });
    await open(page, "/tonight");

    await page.getByRole("button", { name: "Ask Barid", exact: true }).click();
    const dock = page.locator('aside[aria-label="Ask Barid"]');
    await dock.locator("[data-ask-search]").fill("pool");
    await expect(dock.locator('[data-search-state="preparing"]')).toHaveText("Preparing search…");
    // A search run before the entries were in would find nothing and say so; this one answers once they are.
    await expect(dock.locator('[data-hit="HTL-AHU-POOL"]')).toBeVisible({ timeout: READY_MS });
    await expect(dock.locator('[data-search-state="preparing"]')).toHaveCount(0);
    await expect(dock.getByText(/Nothing in the graph matches/)).toHaveCount(0);
  });
});
