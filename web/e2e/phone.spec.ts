import type { Page } from "@playwright/test";

import { expect, open, test, READY_MS } from "./fixtures";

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

test("the first tour step keeps the card it points at in view", async ({ page }) => {
  await page.goto("/#/today?tour=1&theme=dark");
  // The tour's first step points at a card, which is there once the store has loaded.
  await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
  const step = page.locator("[data-tour-card]");
  await expect(step).toBeVisible();
  const target = page.locator('[data-tour="needs"]');
  await expect(target).toBeVisible();
  const [s, t] = [await step.boundingBox(), await target.boundingBox()];
  if (!s || !t) throw new Error("the step and its target both need a box");
  const overlaps = s.x < t.x + t.width && t.x < s.x + s.width && s.y < t.y + t.height && t.y < s.y + s.height;
  expect(overlaps, `the step ${JSON.stringify(s)} covers its target ${JSON.stringify(t)}`).toBe(false);
  const view = page.viewportSize();
  expect(s.x).toBeGreaterThanOrEqual(0);
  expect(s.x + s.width).toBeLessThanOrEqual(view?.width ?? 0);
  expect(s.y + s.height).toBeLessThanOrEqual(view?.height ?? 0);
});
