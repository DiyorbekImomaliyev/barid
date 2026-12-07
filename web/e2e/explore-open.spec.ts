import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { expect, open, test } from "./fixtures";
import { DAY, runningAt, store, type StoreFault } from "./store";

/**
 * Explore tells what runs from what ended: the marks follow the findings running at the selected time, the panel
 * separates running from earlier, and a selected finding shows the hours behind it. Every expectation is read from the
 * bundle on disk, never typed.
 */

/** Opens the side panel where it is a sheet. */
async function dock(page: Page) {
  const details = page.getByRole("button", { name: "Details", exact: true });
  if ((await details.isVisible()) && (await details.getAttribute("aria-expanded")) === "false") await details.click();
}

/** The campus level, with no finding selected, so the panel lists the buildings. */
const SITE = "/explore?level=site&finding=none";

const buildingRow = (page: Page, name: string) =>
  page
    .locator("section")
    .filter({ has: page.getByRole("heading", { level: 3, name: "Buildings", exact: true }) })
    .getByRole("button", { name: new RegExp(`\\b${name}\\b`) });

/** Moves the app time from the first hour by whole days with the time bar's keys. */
async function stepDays(page: Page, days: number) {
  const slider = page.getByRole("slider", { name: "Time", exact: true });
  await slider.focus();
  await page.keyboard.press("Home");
  for (let i = 0; i < days; i++) await page.keyboard.press("Shift+ArrowRight");
  return Number(await slider.getAttribute("aria-valuenow"));
}

test.describe("what Explore marks and lists, from the findings running at the selected time", () => {
  const { faults, latest, buildings, earliest } = store();

  test("at the latest hour only the buildings of the running findings are marked", async ({ page }) => {
    const running = runningAt(faults, latest);
    expect(running.length).toBeGreaterThan(0);
    expect(running.length).toBeLessThan(faults.length / 4);
    await open(page, SITE);
    await dock(page);
    for (const [code, name] of buildings) {
      const id = `QA-DOH-${code}`;
      const n = running.filter((f) => f.building === id).length;
      const row = buildingRow(page, name);
      await expect(row).toBeVisible();
      if (n) {
        await expect(row).toContainText(`${String(n)} ${n === 1 ? "finding" : "findings"}`);
        await expect(row.getByRole("img")).toHaveCount(1);
      } else {
        await expect(row).not.toContainText("finding");
        await expect(row.getByRole("img")).toHaveCount(0);
      }
    }
  });

  test("a building with nothing running reads calm, and the others carry their status", async ({ page }) => {
    const running = runningAt(faults, latest);
    const calm = [...buildings].find(([code]) => !running.some((f) => f.building === `QA-DOH-${code}`));
    const busy = [...buildings].find(([code]) => running.some((f) => f.building === `QA-DOH-${code}`));
    if (!calm || !busy) throw new Error("the store should have both a calm and a busy building");
    await open(page, `/explore?building=QA-DOH-${calm[0]}&finding=none&floor=none`);
    await dock(page);
    await expect(page.getByRole("heading", { level: 2, name: calm[1] })).toBeVisible();
    await expect(page.getByText("No open finding").first()).toBeVisible();
    await open(page, `/explore?building=QA-DOH-${busy[0]}&finding=none&floor=none`);
    await dock(page);
    await expect(page.getByRole("heading", { level: 2, name: busy[1] })).toBeVisible();
    await expect(page.getByText("No open finding")).toHaveCount(0);
  });

  test("scrubbing back marks the buildings of the findings that ran then", async ({ page, isMobile }) => {
    test.skip(isMobile, "Stepping the time bar by key is a desktop control.");
    // The first whole day after the start when a finding ended since is running in a building none runs in now.
    const now = new Set(runningAt(faults, latest).map((f) => f.building));
    let days = 1;
    let then: StoreFault[] = [];
    for (; days < 365; days++) {
      then = runningAt(faults, earliest + days * DAY);
      if (then.some((f) => !now.has(f.building))) break;
    }
    expect(days).toBeLessThan(365);
    await open(page, SITE);
    const t = await stepDays(page, days);
    expect(t).toBe(earliest + days * DAY);
    for (const [code, name] of buildings) {
      const n = then.filter((f) => f.building === `QA-DOH-${code}`).length;
      const row = buildingRow(page, name);
      if (n) await expect(row).toContainText(`${String(n)} ${n === 1 ? "finding" : "findings"}`);
      else await expect(row).not.toContainText("finding");
    }
  });

  test("the panel lists what runs first, then Earlier with its count, collapsed, each ended finding with its end date", async ({ page }) => {
    // The room group with the most history.
    const zones = new Map<string, StoreFault[]>();
    for (const f of faults.filter((x) => x.kind === "Zone")) zones.set(f.equipment, [...(zones.get(f.equipment) ?? []), f]);
    const [zone, here] = [...zones].sort((a, b) => b[1].length - a[1].length)[0] ?? ["", []];
    const running = runningAt(here, latest);
    const earlier = here.filter((f) => f.to !== null && f.to <= latest);
    expect(running.length).toBeGreaterThan(0);
    expect(earlier.length).toBeGreaterThan(0);
    const floor = zone.split("-").slice(0, 2).join("-");
    await open(page, `/explore?floor=${floor}&zone=${zone}&finding=none`);
    await dock(page);
    await expect(page.getByRole("heading", { level: 3, name: `Findings · ${String(running.length)}` })).toBeVisible();
    const rows = page.locator('[id^="f-"]:visible');
    await expect(rows).toHaveCount(running.length);
    for (const row of await rows.all()) await expect(row).toContainText(/^[^A-Z]*[A-Z]/);
    const toggle = page.getByRole("button", { name: `Earlier · ${String(earlier.length)}` });
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await toggle.click();
    await expect(rows).toHaveCount(running.length + earlier.length);
    // One finding is one row, named in plain words: no ids, no long rule title.
    for (const title of await rows.allTextContents()) {
      expect(title).not.toMatch(/[A-Z]{2,}-[A-Z0-9]+-/);
      expect(title).not.toMatch(/while none of its rooms is scheduled/);
    }
    await expect(page.getByText(/^Ended \d+ \w+ \d{4}$/)).toHaveCount(earlier.length);
    await expect(page.getByText(/^Since \d+ \w+ \d{4}$/)).toHaveCount(running.length);
  });

  test("the full rule title and the ids are one click away on the selected finding", async ({ page }) => {
    const f = runningAt(faults, latest)[0];
    if (!f) throw new Error("nothing is running");
    await open(page, `/explore?finding=${encodeURIComponent(f.card)}`);
    await dock(page);
    const card = page.locator(`article[data-card="${f.card}"]`);
    await expect(card).toBeVisible();
    const toggle = card.getByRole("button", { name: "Rule and ids" });
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await toggle.click();
    await expect(card.getByText(f.id, { exact: true })).toBeVisible();
  });
});

test.describe("the hours behind a finding", () => {
  const { faults, latest, hourlyDays } = store();

  for (const kind of ["Zone", "AHU", "ETS"] as const) {
    test(`a running ${kind === "Zone" ? "room group" : kind === "AHU" ? "air unit" : "cooling station"} finding shows its lanes`, async ({ page }) => {
      const f = runningAt(faults, latest).find((x) => x.kind === kind);
      if (!f) throw new Error(`no running finding on a ${kind}`);
      await open(page, `/explore?finding=${encodeURIComponent(f.card)}`);
      const lanes = page.getByRole("region", { name: "Evidence lanes" });
      await expect(lanes).toBeVisible();
      await expect(page.getByText("No hourly lanes yet")).toHaveCount(0);
      const sentence = kind === "Zone" ? /^(Cooled to \d|\d+\.\d °C against)/ : kind === "ETS" ? /^Returns only/ : /^(Cooled \d+ kWh|Supply air)/;
      await expect(lanes.getByText(sentence).first()).toBeVisible();
      // The finding's hours are marked, and the lane reads at the app time.
      await expect(lanes.getByRole("slider", { name: "Time cursor" })).toBeVisible();
    });
  }

  test("an ended finding outside the hourly readings shows its days, and says hourly readings are kept for the last days only", async ({ page }) => {
    const ended = faults.find((f) => f.to !== null && f.to < latest - (hourlyDays + 40) * DAY && f.to > latest - 330 * DAY);
    if (!ended) throw new Error("no finding ended in the year of daily readings");
    await open(page, `/explore?finding=${encodeURIComponent(ended.card)}`);
    const lanes = page.getByRole("region", { name: "Evidence lanes" });
    await expect(lanes).toBeVisible();
    await expect(page.getByText(`Hourly readings are kept for the last ${String(hourlyDays)} days only; this one is shown by the day.`)).toBeVisible();
  });

  test("every finding says what its hours are, or why there are none", async ({ page }) => {
    test.skip(test.info().project.name === "phone", "One pass on the desktop is enough.");
    const sample = [faults.find((f) => f.to !== null && f.to < latest - 500 * DAY), faults.find((f) => f.kind === "AHU" && f.to !== null)].filter(
      (f): f is StoreFault => Boolean(f),
    );
    for (const f of sample) {
      await open(page, `/explore?finding=${encodeURIComponent(f.card)}`);
      await expect(page.getByRole("region", { name: "Evidence" }).first()).toBeVisible();
      await expect(page.getByText("No hourly lanes yet")).toHaveCount(0);
    }
  });

  test("a selected finding with its lanes has no axe violations, in both themes", async ({ page }) => {
    const f = runningAt(faults, latest).find((x) => x.kind === "Zone") ?? runningAt(faults, latest)[0];
    if (!f) throw new Error("nothing is running");
    for (const theme of ["dark", "light"] as const) {
      await open(page, `/explore?finding=${encodeURIComponent(f.card)}`, { theme });
      await dock(page);
      await expect(page.getByRole("region", { name: "Evidence lanes" })).toBeVisible();
      const violations = (await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze()).violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ") ?? ""}`);
      expect(violations, theme).toEqual([]);
    }
  });
});
