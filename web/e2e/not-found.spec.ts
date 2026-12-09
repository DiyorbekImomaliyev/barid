/**
 * An address no screen answers says so plainly and offers one way back: to the site's first screen, Today on the
 * campus and Tonight on the hotel.
 */
import { expect, open, test } from "./fixtures";

for (const [site, route, home, back] of [
  ["campus", "/nonexistent", "Today", /#\/today/],
  ["hotel", "/start?site=hotel", "Tonight", /#\/tonight/],
] as const) {
  test(`an unknown address on the ${site} leads back to ${home}`, async ({ page }) => {
    await open(page, route);
    await expect(page.getByRole("heading", { level: 1, name: "No screen at this address" })).toBeVisible();
    await expect(page.getByText(/later round|Not here yet/)).toHaveCount(0);
    const main = page.locator("main");
    await expect(main.getByRole("button")).toHaveCount(1);
    await main.getByRole("button", { name: `Open ${home}` }).click();
    await expect(page).toHaveURL(back);
    await expect(page.getByRole("heading", { level: 1, name: home })).toBeVisible();
  });
}

test("the host's page for a missing path sends the visitor into the app", async ({ page }) => {
  await page.goto("/404.html");
  await expect(page).toHaveURL(/\/#\/today/);
  await expect(page.getByRole("heading", { level: 1, name: "Today" })).toBeVisible();
});
