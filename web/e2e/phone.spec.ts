import type { Page } from "@playwright/test";

import { expect, open, test } from "./fixtures";

test.skip(({ isMobile }) => !isMobile, "the campus path at phone width runs in the phone project");

async function noSidewaysScroll(page: Page, where: string) {
  const over = await page.evaluate(() => {
    const el = document.documentElement;
    return { scroll: el.scrollWidth, client: el.clientWidth };
  });
  expect(over.scroll, `${where}: page is wider than the screen`).toBeLessThanOrEqual(over.client);
}

test("the campus path at 390 px: Today, a Review, Savings, without sideways scroll", async ({ page }) => {
  await open(page, "/today");
  await noSidewaysScroll(page, "Today");

  await page.locator('a[href*="/review"]').first().click();
  await expect(page).toHaveURL(/\/findings\/.+\/review/);
  await expect(page.locator("#root")).toHaveAttribute("data-ready", "true");
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
  await noSidewaysScroll(page, "Review");

  await page.getByRole("button", { name: "Menu", exact: true }).click();
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: /^Savings/ }).click();
  await expect(page).toHaveURL(/#\/savings/);
  await expect(page.locator("#root")).toHaveAttribute("data-ready", "true");
  await expect(page.getByRole("heading", { level: 1, name: "Savings" })).toBeVisible();
  await noSidewaysScroll(page, "Savings");
});

for (const route of ["/explore", "/charts", "/audit", "/tonight"]) {
  test(`${route} fits the phone width`, async ({ page }) => {
    await open(page, route);
    await noSidewaysScroll(page, route);
  });
}
