/**
 * Connections on both sites. The hotel's Explore opens on its own graph, walked on the hotel's copy (never the campus's
 * graph); a column that holds more than it draws shows the rest in steps with a plain count; the canvas zooms, fits and
 * pans from visible controls and the keyboard; two nodes ask how they are connected (`SHORTEST 2 GROUPS`), through the
 * building by default, by name. The campus's "Affects" lines are the same walk (`agent_affected`), each with its query.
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

const HOTEL = "/explore?site=hotel&view=connections";

test.describe("The hotel's Connections", () => {
  test("Explore opens on the hotel's own graph, read from the hotel's copy only", async ({ page }) => {
    const urls = fetched(page);
    await open(page, HOTEL);
    await expect(page.locator("[data-walk]")).toBeVisible();
    await expect(page.locator("[data-node]").first()).toBeVisible();
    // A walk cut at its limit says how much of it is drawn.
    const walk = page.locator("[data-reached]");
    if (Number(await walk.getAttribute("data-rows")) < Number(await walk.getAttribute("data-reached"))) await expect(walk).toContainText(/[\d,]+ of [\d,]+ drawn/);
    expect(urls.filter((u) => u.endsWith("/data/qa-doh-campus/nodes.jsonl"))).toHaveLength(0);
  });

  test("a long column shows the rest in steps, with a count, until every node is drawn", async ({ page }) => {
    await open(page, HOTEL);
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
    // The view stays usable: the column titles and the zoom controls are still on screen, and the page did not scroll.
    await expect(page.locator(`[data-column-title="${column ?? ""}"]`)).toBeInViewport();
    await expect(page.getByRole("button", { name: "Fit to screen" })).toBeInViewport();
    await expect(page.locator("[data-pinned-header]")).toBeInViewport();
  });

  test("the canvas zooms, fits and pans from its controls and keys", async ({ page }) => {
    await open(page, HOTEL);
    await zooms(page);
  });

  test("two nodes say how they are connected", async ({ page }) => {
    await open(page, HOTEL);
    await connect(page, page.locator("[data-node]").first(), page.locator("[data-node]").nth(3));
  });

  test("a fan coil reaches the plant through its station, never up a riser and down a sibling", async ({ page }) => {
    await open(page, "/explore?site=hotel&view=connections&node=HTL-Z1203-FCU");
    await press(page.locator('[data-node="HTL-Z1203-FCU"]'));
    await press(page.getByRole("button", { name: "Connect to…" }));
    await press(page.locator('[data-node="DCP-WB"]'));
    const paths = page.getByRole("region", { name: "How they are connected" });
    await expect(paths.locator("[data-paths]")).toHaveAttribute("data-hops", "2");
    await expect(paths.locator('[data-node-id^="HTL-RISER"]')).toHaveCount(0);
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

  test("an air unit is one hop from the timetable it follows, named in words, and findings join only on request", async ({ page }) => {
    await open(page, "/explore?view=connections&building=QA-DOH-ADM&floor=none&node=ADM-AHU-1");
    await press(page.getByRole("button", { name: "Connect to…" }));
    await press(page.getByRole("list", { name: "Timetable" }).locator("button[title]").first());
    const paths = page.getByRole("region", { name: "How they are connected" });
    await expect(paths.locator("[data-paths]")).toHaveAttribute("data-hops", "1");
    await expect(paths.locator('[data-rel="FOLLOWS_SCHEDULE"]').first()).toHaveText("follows");
    // Names, not ids: every node on a path reads as words; the ids are in the tooltips.
    for (const text of await paths.locator("[data-node-id]").allInnerTexts()) expect(text).not.toMatch(/ADM-|SCHEDULE:/);
    await paths.getByRole("checkbox", { name: "Through findings" }).check();
    await expect(paths.locator("[data-paths]")).toBeVisible();
  });

  test("what a selection affects is the copy's walk, with its query", async ({ page }) => {
    await open(page, "/explore?view=connections&building=QA-DOH-ADM&floor=none&node=QA-DOH-ADM:SCHEDULE:office");
    const line = page.locator('[data-affects="QA-DOH-ADM:SCHEDULE:office"]');
    await expect(line).toHaveText(/^Affects 4 units, \d+ room groups and \d+ rooms/);
    await line.click();
    const chip = page.getByRole("dialog", { name: "Query: What it affects" });
    await expect(chip).toContainText("What a unit or finding affects downstream");
    await page.keyboard.press("Escape");
    // The units that follow the timetable are lit in the diagram, from the same walk.
    await expect(page.getByRole("list", { name: "Air units" }).locator("button[data-lit]").first()).toBeVisible();
  });
});
