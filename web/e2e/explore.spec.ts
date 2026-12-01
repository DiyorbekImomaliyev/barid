import type { Page } from "@playwright/test";

import { expect, open, test } from "./fixtures";

/** The fields Explore reads from the store through catalogue queries, never from a fixture. */
const FROM_STORE = ["campus", "faults", "rules"];

/** The first finding Today lists, by id. */
async function firstFinding(page: Page): Promise<string> {
  await open(page, "/today");
  const href = (await page.locator('a[href*="/explore?finding="]').first().getAttribute("href")) ?? "";
  const id = new URLSearchParams(href.split("?")[1] ?? "").get("finding");
  expect(id, "a finding on Today links to Explore").toBeTruthy();
  return id ?? "";
}

/** The fields the "Sample" pill names on the open screen; none when it is not shown. */
async function sampleFields(page: Page): Promise<string[]> {
  const pill = page.getByTestId("sample-pill");
  if ((await pill.count()) === 0) return [];
  return ((await pill.first().getAttribute("data-fields")) ?? "").split(" ").filter(Boolean);
}

test.describe("Explore on the store", () => {
  test("the 3D campus is drawn from the store, and the pill names none of its fields", async ({ page }) => {
    await open(page, "/explore");
    await expect(page.locator('canvas[aria-label^="3D model of QA-DOH Campus. 4 buildings"]')).toBeVisible();
    const fields = await sampleFields(page);
    for (const field of FROM_STORE) expect(fields, field).not.toContain(field);
  });

  test("without WebGL the floors stand in, from the same store data", async ({ page }) => {
    await open(page, "/explore?webgl=off");
    await expect(page.getByText("3D is not available on this device.")).toBeVisible();
    await expect(page.locator("canvas")).toHaveCount(0);
    for (const field of FROM_STORE) expect(await sampleFields(page), field).not.toContain(field);
  });

  test("Connections lights a finding's path: plant, transfer station, air unit, room group and rooms", async ({ page }) => {
    const finding = await firstFinding(page);
    await open(page, `/explore?finding=${finding}&view=connections`);
    for (const column of ["Cooling plant", "Cooling stations", "Air units", "Room groups", "Rooms"]) {
      await expect(page.getByRole("list", { name: column }).locator("button[data-lit]").first(), column).toBeVisible();
    }
    // Off the path, nothing is lit: another building's station sits quiet.
    await expect(page.getByRole("list", { name: "Cooling stations" }).locator("button:not([data-lit])").first()).toBeVisible();
  });

  test("the year view plays from the first hour the time can stand on, and the twin follows", async ({ page, isMobile }) => {
    test.skip(isMobile, "The range menu is a desktop control.");
    await open(page, "/explore");
    const slider = page.getByRole("slider", { name: "Time" });
    const min = Number(await slider.getAttribute("aria-valuemin"));
    const max = Number(await slider.getAttribute("aria-valuemax"));
    await page.getByRole("button", { name: /^Range:/ }).click();
    await page.getByRole("menuitemradio", { name: "Year view" }).click();
    await page.getByRole("button", { name: "Play the year" }).click();
    // It starts at the window's first hour and moves forward, hour by hour, towards the latest data.
    await expect.poll(async () => Number(await slider.getAttribute("aria-valuenow"))).toBeGreaterThan(min);
    const now = Number(await slider.getAttribute("aria-valuenow"));
    expect(now).toBeLessThan(max);
    expect(now - min).toBeLessThan(7 * 24 * 3_600_000);
    await page.getByRole("button", { name: "Pause" }).click();
    await expect(page.locator('canvas[aria-label^="3D model of QA-DOH Campus"]')).toBeVisible();
  });

  test("the hotel stays on its sample, and says so", async ({ page }) => {
    await open(page, "/explore?site=hotel");
    expect(await sampleFields(page)).toContain("hotel");
  });
});
