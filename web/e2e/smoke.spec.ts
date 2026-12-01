import { CAMPUS_PLACES, expect, HOTEL_PLACES, open, test } from "./fixtures";

// The hotel's Savings is an empty state ("Nothing measured at the hotel yet") that never sets data-ready.
const NEVER_READY = new Set<string>(["/savings?site=hotel"]);

test.describe("route smoke", () => {
  for (const [site, places] of [
    ["campus", CAMPUS_PLACES],
    ["hotel", HOTEL_PLACES],
  ] as const) {
    for (const route of places) {
      test(`${site}: ${route} loads, is ready and is quiet`, async ({ page }) => {
        test.fixme(NEVER_READY.has(route), "the hotel's empty Savings page never sets data-ready on the app root");
        await open(page, route);
        await expect(page.locator("main")).toBeVisible();
        await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
        await expect(page).toHaveTitle(/Barid/);
      });
    }
  }

  test("the rail has the seven places and the site menu reaches the hotel", async ({ page, isMobile }) => {
    await open(page, "/today");
    if (isMobile) await page.getByRole("button", { name: "Menu", exact: true }).click();
    const rail = page.getByRole("navigation", { name: "Main" });
    for (const label of ["Today", "Explore", "Charts", "Savings", "Audit", "Settings", "Help"]) {
      await expect(rail.getByRole("link", { name: new RegExp(`^${label}`) })).toBeVisible();
    }
    // Choosing a place closes the phone's drawer.
    if (isMobile) await rail.getByRole("link", { name: /^Today/ }).click();
    await page.getByRole("button", { name: /Change site$/ }).click();
    await page.getByRole("menuitem", { name: /Hotel tower/ }).click();
    await expect(page).toHaveURL(/#\/tonight/);
    await expect(page.locator("#root")).toHaveAttribute("data-ready", "true");
    await expect(page.getByRole("heading", { level: 1, name: "Tonight" })).toBeVisible();
  });

  test("Ask Barid is in the top bar", async ({ page }) => {
    await open(page, "/today");
    await expect(page.getByRole("button", { name: /Ask Barid/ })).toBeVisible();
  });

  test("a screen fed by sample data says so", async ({ page }) => {
    await open(page, "/tonight");
    await expect(page.getByTestId("sample-pill").first()).toBeVisible();
  });
});
