/**
 * The first visit's three ways in: on each site's home the tour opens with three choices, and each lands on its screen
 * in the state its step describes. Dismissed once, it stays dismissed; a first visit that starts elsewhere still sees
 * it on the home.
 */
import type { Page } from "@playwright/test";

import { expect, READY_MS, test } from "./fixtures";

const start = (page: Page) => page.locator('[data-tour-card="start"]');

async function home(page: Page, route: "/today" | "/tonight") {
  await page.goto(`/#${route}?theme=dark`);
  await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
  await expect(start(page)).toBeVisible();
}

for (const [site, route, why, card] of [
  ["campus", "/today", "See why a room is cold", /too_cold|overcooled/],
  ["hotel", "/tonight", "See why a room is too humid", /humidity_high.*site=hotel/],
] as const) {
  test.describe(`The start on the ${site}`, () => {
    test("offers three ways in, and Why lands on a card with its path open", async ({ page }) => {
      await home(page, route);
      await expect(start(page).getByRole("button")).toHaveText([why, "See the measured saving", "Check the record", "Dismiss"]);
      await start(page).getByRole("button", { name: why }).click();
      await expect(page).toHaveURL(new RegExp(`/findings/.+/review`));
      expect(decodeURIComponent(page.url())).toMatch(card);
      await expect(page.getByRole("button", { name: "Hide why" })).toBeVisible({ timeout: READY_MS });
      const step = page.locator('[data-tour-card="why"]');
      await expect(step.getByRole("heading")).toHaveText("Why Barid thinks so");
      await step.getByRole("button", { name: "Next" }).click();
      await expect(step.getByRole("heading")).toHaveText("Approving is safe to try");
      await step.getByRole("button", { name: "Done" }).click();
      await expect(step).toHaveCount(0);
    });

    test("the saving lands on Savings with its measured figure ringed", async ({ page }) => {
      await home(page, route);
      await start(page).getByRole("button", { name: "See the measured saving" }).click();
      await expect(page).toHaveURL(site === "hotel" ? /#\/savings\?site=hotel/ : /#\/savings/);
      await expect(page.locator('[data-tour-card="saving"]')).toBeVisible({ timeout: READY_MS });
      await expect(page.locator("[data-headline]").first()).toBeVisible();
    });

    test("the record lands on Audit with Verify ringed", async ({ page }) => {
      await home(page, route);
      await start(page).getByRole("button", { name: "Check the record" }).click();
      await expect(page).toHaveURL(site === "hotel" ? /#\/audit\?site=hotel/ : /#\/audit/);
      await expect(page.locator('[data-tour-card="record"]')).toBeVisible({ timeout: READY_MS });
      await expect(page.locator('[data-tour="verify"]')).toBeVisible();
    });
  });
}

test("dismissed once, the start stays dismissed on both homes", async ({ page }) => {
  await home(page, "/today");
  await start(page).getByRole("button", { name: "Dismiss" }).click();
  await expect(start(page)).toHaveCount(0);
  await page.reload();
  await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
  await page.goto("/#/tonight?theme=dark");
  await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
  await expect(start(page)).toHaveCount(0);
});

test("a first visit that opens elsewhere sees the start on reaching the home", async ({ page }) => {
  await page.goto("/#/help?theme=dark");
  await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
  await expect(start(page)).toHaveCount(0);
  // The same page load, as a click in the rail moves it.
  await page.goto("/#/today?theme=dark");
  await expect(start(page)).toBeVisible({ timeout: READY_MS });
});
