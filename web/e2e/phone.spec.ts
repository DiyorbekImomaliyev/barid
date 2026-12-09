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

test("on a phone, Review's Show why and the message after Approve stay inside the screen", async ({ page }) => {
  await open(page, `/findings/${encodeURIComponent("C-zone_too_cold:ENG-L1-Z2:20260906T1600")}/review`);
  const inside = (what: string, box: { x: number; width: number } | null) => {
    const width = page.viewportSize()?.width ?? 0;
    expect(box, what).not.toBeNull();
    expect((box?.x ?? 0) + (box?.width ?? 0), `${what} reaches past the right edge`).toBeLessThanOrEqual(width);
    expect(box?.x ?? -1, `${what} starts left of the screen`).toBeGreaterThanOrEqual(0);
  };
  inside("Show why", await page.getByRole("button", { name: "Show why" }).boundingBox());
  await page.getByRole("button", { name: /^Approve/ }).click();
  const message = page.locator("[role=status][aria-live=polite] > div").first();
  await expect(message).toContainText("Approved");
  inside("The message", await message.boundingBox());
});

for (const route of ["/explore", "/charts", "/audit", "/tonight"]) {
  test(`${route} fits the phone width`, async ({ page }) => {
    await open(page, route);
    await noSidewaysScroll(page, route);
  });
}

/** Every visible control of a part of the page lies inside the screen. */
async function inside(page: Page, selector: string) {
  const width = page.viewportSize()?.width ?? 0;
  for (const box of await page.locator(selector).evaluateAll((els) => els.filter((e) => e.getClientRects().length).map((e) => e.getBoundingClientRect().toJSON() as DOMRect))) {
    expect(box.x, selector).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width, selector).toBeLessThanOrEqual(width + 0.5);
  }
}

for (const route of ["/explore?view=connections&building=QA-DOH-LH&floor=none", "/explore?site=hotel&view=connections"]) {
  test(`${route} opens readable, not shrunk to fit`, async ({ page }) => {
    await open(page, route);
    const canvas = page.getByRole("group", { name: /Zoom with plus and minus/ }).first();
    await expect(canvas).toBeVisible();
    expect(Number(await canvas.getAttribute("data-zoom"))).toBeGreaterThanOrEqual(0.8);
    await inside(page, 'main [role="toolbar"] button, main h1 ~ * button');
    await noSidewaysScroll(page, route);
  });
}

test("Explore's toolbars fit the phone, in 3D on both sites", async ({ page }) => {
  for (const route of ["/explore", "/explore?site=hotel"]) {
    await open(page, route);
    await inside(page, 'main [role="toolbar"] button:visible, main [role="radiogroup"] :visible');
    await noSidewaysScroll(page, route);
  }
});

test("the tour's start and its three ways in fit the phone", async ({ page }) => {
  await page.goto("/#/today?tour=1&theme=dark");
  await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
  const step = page.locator('[data-tour-card="start"]');
  await expect(step).toBeVisible();
  await expect(step.getByRole("list", { name: "Ways in" }).getByRole("button")).toHaveCount(3);
  const s = await step.boundingBox();
  if (!s) throw new Error("the start needs a box");
  const view = page.viewportSize();
  expect(s.x).toBeGreaterThanOrEqual(0);
  expect(s.x + s.width).toBeLessThanOrEqual(view?.width ?? 0);
  expect(s.y + s.height).toBeLessThanOrEqual(view?.height ?? 0);
  // Under the page's title, whole: the title reads in full above it.
  const title = await page.getByRole("heading", { level: 1, name: "Today" }).boundingBox();
  if (!title) throw new Error("the title needs a box");
  expect(title.y + title.height).toBeLessThanOrEqual(s.y);
});
