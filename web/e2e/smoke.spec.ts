import { CAMPUS_PLACES, expect, HOTEL_PLACES, open, test } from "./fixtures";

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
    await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: 25_000 });
    await expect(page.getByRole("heading", { level: 1, name: "Tonight" })).toBeVisible();
  });

  test("Ask Barid is in the top bar", async ({ page }) => {
    await open(page, "/today");
    await expect(page.getByRole("button", { name: /Ask Barid/ })).toBeVisible();
  });

  test("a screen fed by sample data says so", async ({ page }) => {
    // Charts still reads the sample fixtures; Tonight no longer does.
    await open(page, "/charts");
    await expect(page.getByTestId("sample-pill").first()).toBeVisible();
    await open(page, "/tonight");
    await expect(page.getByTestId("sample-pill")).toHaveCount(0);
  });
});
