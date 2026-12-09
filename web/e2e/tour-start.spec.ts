/**
 * The first visit's three ways in: on each site's home the tour opens with three choices, and each lands on its screen
 * in the state its step describes. Dismissed once, it stays dismissed; a first visit that starts elsewhere still sees
 * it on the home. The tour's cards sit in the page's flow: never over the page's title, the 3D view, the path or an
 * answer of Ask Barid, on a desktop or a phone.
 */
import type { Locator, Page } from "@playwright/test";

import { expect, READY_MS, test } from "./fixtures";

const start = (page: Page) => page.locator('[data-tour-card="start"]');

/** The two boxes share no area. */
async function apart(a: Locator, b: Locator, what: string) {
  const [x, y] = [await a.boundingBox(), await b.boundingBox()];
  if (!x || !y) throw new Error(`${what}: both need a box`);
  const overlap = x.x < y.x + y.width && y.x < x.x + x.width && x.y < y.y + y.height && y.y < x.y + x.height;
  expect(overlap, `${what} overlap`).toBe(false);
}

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
      // The start sits under the home's title, beside the 3D view (the campus, or the hotel's tower), never over them.
      await apart(start(page), page.getByRole("heading", { level: 1 }), "the start and the title");
      await apart(start(page), site === "hotel" ? page.locator('section[aria-label="Tower"]') : page.locator("section").filter({ has: page.getByRole("heading", { name: "Campus", exact: true }) }), "the start and the 3D view");
      await expect(start(page).getByRole("button", { name: why })).toBeFocused();
      await start(page).getByRole("button", { name: why }).click();
      await expect(page).toHaveURL(new RegExp(`/findings/.+/review`));
      expect(decodeURIComponent(page.url())).toMatch(card);
      await expect(page.getByRole("button", { name: "Hide why" })).toBeVisible({ timeout: READY_MS });
      const step = page.locator('[data-tour-card="why"]');
      await expect(step.getByRole("heading")).toHaveText("Why Barid thinks so");
      // Above the path, beside the button it rings: over neither the path's steps nor, on the campus, its 3D model.
      const path = page.getByRole("list", { name: /^Why/ });
      await expect(path).toBeVisible();
      await apart(step, path, "the step and the path");
      if (site === "campus") await apart(step, page.locator('[data-tour="why-model"]'), "the step and the 3D model");
      await expect(step.getByRole("button", { name: "Next" })).toBeFocused();
      await step.getByRole("button", { name: "Next" }).click();
      await expect(step.getByRole("heading")).toHaveText("Approving is safe to try");
      await apart(step, page.locator('[data-tour="approve"]'), "the step and Approve");
      await apart(step, page.getByRole("heading", { level: 1 }), "the step and the title");
      await expect(step.getByRole("button", { name: "Done" })).toBeFocused();
      await step.getByRole("button", { name: "Done" }).click();
      await expect(step).toHaveCount(0);
    });

    test("the saving lands on Savings with its measured figure ringed", async ({ page }) => {
      await home(page, route);
      await start(page).getByRole("button", { name: "See the measured saving" }).click();
      await expect(page).toHaveURL(site === "hotel" ? /#\/savings\?site=hotel/ : /#\/savings/);
      const step = page.locator('[data-tour-card="saving"]');
      await expect(step).toBeVisible({ timeout: READY_MS });
      await expect(page.locator("[data-headline]").first()).toBeVisible();
      await apart(step, page.locator("[data-headline]").first(), "the step and the measured figure");
      await apart(step, page.getByRole("heading", { level: 1 }), "the step and the title");
    });

    test("the record lands on Audit with Verify ringed", async ({ page }) => {
      await home(page, route);
      await start(page).getByRole("button", { name: "Check the record" }).click();
      await expect(page).toHaveURL(site === "hotel" ? /#\/audit\?site=hotel/ : /#\/audit/);
      const step = page.locator('[data-tour-card="record"]');
      await expect(step).toBeVisible({ timeout: READY_MS });
      await expect(page.locator('[data-tour="verify"]')).toBeVisible();
      // Under Verify and in view with it, on a phone too, where the record is below the fold.
      await expect(step).toBeInViewport();
      await expect(page.locator('[data-tour="verify"]')).toBeInViewport();
      await apart(step, page.locator('[data-tour="verify"]'), "the step and Verify");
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

test("an answer of Ask Barid is never under the start", async ({ page }) => {
  await home(page, "/today");
  await page.getByRole("button", { name: "Ask Barid" }).click();
  const dock = page.locator('aside[aria-label="Ask Barid"]');
  await dock.locator('[data-question="flagship"]').click();
  const answer = dock.getByRole("article", { name: "Recorded answer" });
  await expect(answer.locator("[data-lead]")).toBeVisible();
  // Wherever the answer shows, it is the top layer: the start never covers it.
  const box = await answer.boundingBox();
  if (!box) throw new Error("the answer needs a box");
  const view = page.viewportSize();
  const bottom = Math.min(box.y + box.height, view?.height ?? 0);
  for (const [x, y] of [
    [box.x + 8, box.y + 8],
    [box.x + box.width / 2, (box.y + bottom) / 2],
    [box.x + box.width - 8, bottom - 8],
  ] as const) {
    const onTop = await page.evaluate(([px, py]) => document.elementFromPoint(px, py)?.closest('aside[aria-label="Ask Barid"]') !== null, [x, y] as const);
    expect(onTop, `the answer at ${String(Math.round(x))}, ${String(Math.round(y))}`).toBe(true);
  }
});
