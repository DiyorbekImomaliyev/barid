import type { Page } from "@playwright/test";

import { expect, open, READY_MS, test } from "./fixtures";

/**
 * The app works offline after one visit: the service worker keeps the shell and the bundles the visitor opened, and
 * the visitor's copy of the graph is already in the browser. This spec lets the service worker run (the other specs
 * block it, so a cached shell never stands between them and the build they test).
 */
test.use({ serviceWorkers: "allow" });

test.beforeEach(() => {
  test.skip(test.info().project.name !== "desktop", "One run is enough: the worker and its caches are the same on every project.");
});

/** Wait until the worker controls the page and has kept what it needs to open it again with no network. */
async function cachedForOffline(page: Page) {
  await expect(page.locator("html")).toHaveAttribute("data-offline", "ready", { timeout: 90_000 });
  expect(await page.evaluate(() => navigator.serviceWorker.controller !== null)).toBe(true);
}

async function cacheNames(page: Page): Promise<string[]> {
  return page.evaluate(() => caches.keys());
}

for (const site of [
  { name: "campus", route: "/today" },
  { name: "hotel", route: "/tonight" },
]) {
  test(`${site.name}: after one visit, a reload with no network opens the app and a query runs on the copy`, async ({ page, context }) => {
    await open(page, site.route);
    await cachedForOffline(page);

    await context.setOffline(true);
    await page.reload();
    await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
    await expect(page.locator("[data-offline-note]")).toHaveText("Offline: reading your copy");
    const card = page.locator("article[data-card]").first();
    await expect(card).toBeVisible();

    // A query chip runs its catalogue query again, on the copy, with no network.
    await card.getByRole("link", { name: "Review" }).click();
    await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
    const chip = page.getByRole("button", { name: /^Query behind the finding/ }).first();
    await chip.click();
    await expect(page.getByRole("dialog", { name: /^Query: / })).toContainText(/\d+ rows?/);

    await context.setOffline(false);
    await expect(page.locator("[data-offline-note]")).toHaveCount(0);
  });
}

test("a new build's worker deletes the old build's shell, and a rebuilt bundle replaces its cache", async ({ page }) => {
  // Caches as an earlier build and an earlier campus bundle would have left them, made before the page's scripts run.
  await page.addInitScript(() => {
    void caches.open("barid-shell-0ld0b11d").then((c) => c.put("/stale", new Response("an earlier build")));
    void caches.open("barid-data-qa-doh-campus-0000000000000000").then((c) => c.put("/stale", new Response("an earlier bundle")));
  });
  await open(page, "/today");
  await cachedForOffline(page);
  const names = await cacheNames(page);
  const shells = names.filter((n) => n.startsWith("barid-shell-"));
  expect(shells).toHaveLength(1);
  expect(shells).not.toContain("barid-shell-0ld0b11d");
  expect(names).not.toContain("barid-data-qa-doh-campus-0000000000000000");
  expect(names.filter((n) => n.startsWith("barid-data-qa-doh-campus-"))).toHaveLength(1);
  // The new shell holds the page and the engine.
  const held = await page.evaluate(async (name) => (await (await caches.open(name)).keys()).map((r) => new URL(r.url).pathname), shells[0] ?? "");
  expect(held.some((p) => p.endsWith(".wasm"))).toBe(true);
  expect(held).toContain("/");
});
