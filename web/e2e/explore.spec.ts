import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { expect, open, test, READY_MS } from "./fixtures";

/** The fields the "Sample" pill names on the open screen; none when it is not shown. */
async function sampleFields(page: Page): Promise<string[]> {
  const pill = page.getByTestId("sample-pill");
  if ((await pill.count()) === 0) return [];
  return ((await pill.first().getAttribute("data-fields")) ?? "").split(" ").filter(Boolean);
}

const axe = async (page: Page) =>
  (await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze()).violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ") ?? ""}`);

/** The Lecture Hall unit's card: four first-floor room groups cooled while empty and too cold, one cause. */
const CLASSROOMS = "C-zone_overcooled_unscheduled:LH-L1-Z1:20251217T0600";

/** The selected card in the side panel, opened first where the panel is a sheet. */
async function selectedCard(page: Page, id: string) {
  const card = page.locator(`article[data-card="${id}"][aria-current="true"]`);
  const details = page.getByRole("button", { name: "Details", exact: true });
  if ((await details.isVisible()) && (await details.getAttribute("aria-expanded")) === "false") await details.click();
  await expect(card).toBeVisible();
  return card;
}

test.describe("Explore on the store", () => {
  test("the 3D campus, its clock and its readings come from the store, so no Sample pill shows", async ({ page }) => {
    await open(page, "/explore");
    await expect(page.locator('canvas[aria-label^="3D model of QA-DOH Campus. 4 buildings"]')).toBeVisible();
    // The clock is the store's last hour of data.
    await expect(page.locator("[data-clock]").first()).toHaveText(/31 Oct 2026, 23:00/);
    expect(await sampleFields(page)).toEqual([]);
  });

  test("without WebGL the floors stand in, from the same store data", async ({ page }) => {
    await open(page, "/explore?webgl=off");
    await expect(page.getByText("3D is not available on this device.")).toBeVisible();
    await expect(page.locator("canvas")).toHaveCount(0);
    expect(await sampleFields(page)).toEqual([]);
  });

  test("a selected card shows its judgment, work order and evidence from the store, and opens the real Review", async ({ page }) => {
    await open(page, `/explore?finding=${encodeURIComponent(CLASSROOMS)}`);
    const card = await selectedCard(page, CLASSROOMS);
    await expect(card).toContainText("Lecture Hall air unit 2");
    await expect(card.getByText(/% sure$/)).toBeVisible();
    await expect(card).toContainText(/Work order\s*WO-e8ced5148a09 · proposed/);
    for (const chip of ["The finding", "The reasoning"]) await expect(card.getByRole("button", { name: new RegExp(`^Query behind ${chip.toLowerCase()}`) })).toBeVisible();
    expect(await sampleFields(page)).toEqual([]);
    await card.getByRole("link", { name: "Review" }).click();
    await expect(page).toHaveURL(new RegExp(`#/findings/${encodeURIComponent(CLASSROOMS)}/review`));
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Lecture Hall air unit 2");
    expect(await sampleFields(page)).toEqual([]);
  });

  test("Today's place link opens Explore on that card", async ({ page }) => {
    await open(page, "/today?list=all");
    await page.locator(`article[data-card="${CLASSROOMS}"]`).getByRole("navigation", { name: /^Where:/ }).getByRole("link").first().click();
    await expect(page).toHaveURL(new RegExp(`finding=${encodeURIComponent(CLASSROOMS)}`));
    await expect(page.locator('canvas[aria-label*="Selected finding:"]')).toHaveAttribute("aria-label", /Open floor: Lecture Hall, /, { timeout: READY_MS });
    await selectedCard(page, CLASSROOMS);
  });

  test("Connections lights the card's path: plant, transfer station, air unit, room group and rooms", async ({ page }) => {
    await open(page, `/explore?view=connections&finding=${encodeURIComponent(CLASSROOMS)}`);
    for (const column of ["Cooling plant", "Cooling stations", "Air units", "Room groups", "Rooms"]) {
      await expect(page.getByRole("list", { name: column }).locator("button[data-lit]").first(), column).toBeVisible();
    }
    // Off the path, nothing is lit: another building's station sits quiet.
    await expect(page.getByRole("list", { name: "Cooling stations" }).locator("button:not([data-lit])").first()).toBeVisible();
    // The path's steps, read on the copy, number the columns; Show why walks them.
    await expect(page.getByRole("button", { name: "Show why" })).toBeEnabled();
    expect(await sampleFields(page)).toEqual([]);
  });

  test("the year view plays from the first hour the time can stand on, and the twin follows", async ({ page, isMobile }) => {
    test.skip(isMobile, "The range menu is a desktop control.");
    await open(page, "/explore");
    const slider = page.getByRole("slider", { name: "Time" });
    const min = Number(await slider.getAttribute("aria-valuemin"));
    const max = Number(await slider.getAttribute("aria-valuemax"));
    // The window is the year to the store's last hour.
    expect(Math.round((max - min) / 86_400_000)).toBe(365);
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

  test("a selected card in 3D and in Connections has no axe violations, in both themes", async ({ page }) => {
    for (const theme of ["dark", "light"] as const) {
      await open(page, `/explore?finding=${encodeURIComponent(CLASSROOMS)}`, { theme });
      await selectedCard(page, CLASSROOMS);
      expect(await axe(page), `3D, ${theme}`).toEqual([]);
      expect(await sampleFields(page)).toEqual([]);
      await open(page, `/explore?view=connections&finding=${encodeURIComponent(CLASSROOMS)}`, { theme });
      await expect(page.getByRole("list", { name: "Rooms" }).locator("button[data-lit]").first()).toBeVisible();
      expect(await axe(page), `Connections, ${theme}`).toEqual([]);
      expect(await sampleFields(page)).toEqual([]);
    }
  });

  test("the hotel site no longer reads a sample: its top bar is the hotel's own", async ({ page }) => {
    await open(page, "/explore?site=hotel");
    expect(await sampleFields(page)).toEqual([]);
  });
});
