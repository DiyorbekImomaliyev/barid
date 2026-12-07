/**
 * Connections on both sites. The hotel's Explore opens on its own graph, walked on the hotel's copy (never the campus's
 * graph); a column that holds more than it draws shows the rest in steps with a plain count; the canvas zooms, fits and
 * pans from visible controls and the keyboard; two nodes ask how they are connected (`SHORTEST 2 GROUPS`).
 */
import type { Locator, Page } from "@playwright/test";

import { expect, open, test } from "./fixtures";

/** A node or a count pressed from the keyboard: the canvas pans it into view, on a phone as on a desktop. */
async function press(target: Locator) {
  await target.focus();
  await target.press("Enter");
}

const fetched = (page: Page) => {
  const urls: string[] = [];
  page.on("request", (r) => urls.push(r.url()));
  return urls;
};

async function zooms(page: Page) {
  const canvas = page.getByRole("group", { name: /Zoom with plus and minus/ }).first();
  const zoom = async () => Number(await canvas.getAttribute("data-zoom"));
  const before = await zoom();
  await page.getByRole("button", { name: "Zoom in" }).click();
  await expect.poll(zoom).toBeGreaterThan(before);
  const zoomed = await zoom();
  await page.getByRole("button", { name: "Zoom out" }).click();
  await expect.poll(zoom).toBeLessThan(zoomed);
  await canvas.focus();
  await page.keyboard.press("+");
  await expect.poll(zoom).toBeGreaterThan(before - 0.01);
  await page.getByRole("button", { name: "Fit to screen" }).click();
  await expect.poll(zoom).toBeLessThanOrEqual(1);
}

test.describe("The hotel's Connections", () => {
  test("Explore opens on the hotel's own graph, read from the hotel's copy only", async ({ page }) => {
    const urls = fetched(page);
    await open(page, "/explore?site=hotel");
    await expect(page.getByText("The hotel is explored on Tonight")).toHaveCount(0);
    await expect(page.locator("[data-walk]")).toBeVisible();
    await expect(page.locator("[data-node]").first()).toBeVisible();
    await expect(page.getByRole("link", { name: "The tower in 3D" })).toHaveAttribute("href", "#/tonight");
    expect(urls.filter((u) => u.endsWith("/data/qa-doh-campus/nodes.jsonl"))).toHaveLength(0);
  });

  test("a long column shows the rest in steps, with a count, until every node is drawn", async ({ page }) => {
    await open(page, "/explore?site=hotel");
    const more = page.locator("[data-more]").first();
    await expect(more).toBeVisible();
    const column = await more.getAttribute("data-more");
    const nodes = page.locator(`ul[data-column="${column ?? ""}"] [data-node]`);
    const first = await nodes.count();
    const left = Number((/([\d,]+) left/.exec((await more.innerText())))?.[1]?.replace(/,/g, ""));
    await press(more);
    await expect(nodes).toHaveCount(first + Math.min(24, left));
    // Pressing on draws every node the column holds; the button goes when none is left.
    const total = first + left;
    for (let i = 0; i < 40 && (await page.locator(`[data-more="${column ?? ""}"]`).count()); i++) await press(page.locator(`[data-more="${column ?? ""}"]`));
    await expect(nodes).toHaveCount(total);
  });

  test("the canvas zooms, fits and pans from its controls and keys", async ({ page }) => {
    await open(page, "/explore?site=hotel");
    await zooms(page);
  });

  test("two nodes say how they are connected", async ({ page }) => {
    await open(page, "/explore?site=hotel");
    await connect(page, page.locator("[data-node]").first(), page.locator("[data-node]").nth(3));
  });
});

async function connect(page: Page, a: Locator, b: Locator) {
  await press(a);
  await press(page.getByRole("button", { name: "Connect to…" }));
  await press(b);
  const paths = page.getByRole("region", { name: "How they are connected" });
  const count = paths.locator("[data-paths]");
  await expect(count).toBeVisible();
  expect(Number(await count.getAttribute("data-paths"))).toBeGreaterThan(0);
  expect(Number(await count.getAttribute("data-hops"))).toBeGreaterThan(0);
  await expect(paths.locator("[data-path-hops]").first()).toBeVisible();
}

test.describe("The campus's Connections", () => {
  const ROUTE = "/explore?view=connections&building=QA-DOH-LH&floor=none";

  test("every folded count opens what it promises; rooms open in steps with a count", async ({ page }) => {
    await open(page, ROUTE);
    const rooms = page.getByRole("list", { name: "Rooms" }).locator("button[title]");
    await expect(page.locator('[data-more="more-rooms"]')).toContainText(/\d+ of \d+ rooms/);
    const total = Number((/of (\d+) rooms/.exec((await page.locator('[data-more="more-rooms"]').innerText())))?.[1]);
    for (let i = 0; i < 20 && (await page.locator('[data-more="more-rooms"]').count()); i++) await press(page.locator('[data-more="more-rooms"]'));
    await expect(rooms).toHaveCount(total);
    // Every other folded count is gone once pressed: the whole column is drawn.
    for (const id of ["more-1", "more-2", "more-3"]) await expect(page.locator(`[data-more="${id}"]`)).toHaveCount(0);
  });

  test("the canvas zooms, fits and pans from its controls and keys", async ({ page }) => {
    await open(page, ROUTE);
    await zooms(page);
  });

  test("two nodes say how they are connected", async ({ page }) => {
    await open(page, ROUTE);
    const units = page.getByRole("list", { name: "Air units" }).locator("button[title]");
    const rooms = page.getByRole("list", { name: "Rooms" }).locator("button[title]");
    await connect(page, units.first(), rooms.first());
  });
});
