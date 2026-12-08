import { CAMPUS_PLACES, expect, HOTEL_PLACES, open, test, READY_MS } from "./fixtures";

test.describe("route smoke", () => {
  for (const [site, places] of [
    ["campus", CAMPUS_PLACES],
    ["hotel", HOTEL_PLACES],
  ] as const) {
    for (const route of places) {
      test(`${site}: ${route} loads, is ready and is quiet`, async ({ page }) => {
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
    // The hotel's store loads here for the first time: the same allowance as opening any page.
    await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
    await expect(page.getByRole("heading", { level: 1, name: "Tonight" })).toBeVisible();
  });

  test("switching site keeps a screen both sites have, on the other site's data", async ({ page }) => {
    await open(page, "/audit");
    await page.getByRole("button", { name: /Change site$/ }).click();
    await page.getByRole("menuitem", { name: /Hotel tower/ }).click();
    await expect(page).toHaveURL(/#\/audit\?site=hotel$/);
    await expect(page.getByRole("button", { name: /^Hotel tower\. Change site$/ })).toBeVisible();
    await expect(page.getByRole("heading", { level: 1, name: "Audit" })).toBeVisible();
    await page.getByRole("button", { name: /Change site$/ }).click();
    await page.getByRole("menuitem", { name: /QA-DOH Campus/ }).click();
    await expect(page).toHaveURL(/#\/audit\?site=campus$/);
  });

  test("Ask Barid is in the top bar", async ({ page }) => {
    await open(page, "/today");
    await expect(page.getByRole("button", { name: /Ask Barid/ })).toBeVisible();
  });
});
