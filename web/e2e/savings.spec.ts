/**
 * Savings on the store: each measured fix with the saving in kWh of electricity, the whole-building result beside it,
 * the plan frozen at approval and the year, all read from the visitor's copy and the bundle. The figures are compared
 * with the Outcome nodes the bundle carries (read from `nodes.jsonl`, never typed).
 */
import AxeBuilder from "@axe-core/playwright";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, open, test } from "./fixtures";

const BUNDLE = join(process.cwd(), "public", "data", "qa-doh-campus");
const HOTEL_BUNDLE = join(process.cwd(), "public", "data", "qa-doh-hotel");
const nf = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
const int = (n: number) => nf.format(Math.round(n)).replace("-", "−");

/** The Outcome of each measured fix as the bundle's graph holds it. */
function outcomes(bundle = BUNDLE): Record<string, Record<string, number | string | boolean | null>> {
  const found: Record<string, Record<string, number | string | boolean | null>> = {};
  for (const line of readFileSync(join(bundle, "nodes.jsonl"), "utf8").split("\n")) {
    if (!line.includes('"Outcome"')) continue;
    const node = JSON.parse(line) as { id: string; props: Record<string, number | string | boolean | null> };
    found[node.id.replace(/-outcome$/, "")] = node.props;
  }
  return found;
}

const store = outcomes();

test.describe("Savings on the store", () => {
  test("each fix's headline and range equal the store's Outcome", async ({ page }) => {
    await open(page, "/savings");
    const main = page.getByRole("main");
    expect(Object.keys(store).sort()).toEqual(["I1", "I2"]);
    // The verdict names the meter it was reached on: I1 its air unit's, I2 the Lecture Hall's building meter.
    const on: Record<string, string> = { I1: "the unit's meter", I2: "the building meter" };
    for (const [id, o] of Object.entries(store)) {
      const card = page.locator(`[data-fix="${id}"]`);
      await expect(card.locator(`[data-headline="${id}"] [data-headline-value]`)).toHaveText(`${int(Number(o.saved_kwh_elec))}\u00a0kWh`);
      await expect(card.locator("[data-range]")).toContainText(`${int(Number(o.ci_low_cal_elec))} to ${int(Number(o.ci_high_cal_elec))}`);
      await expect(card.locator("[data-range]")).toContainText(`${Number(o.saved_pct).toFixed(1)}\u00a0%`);
      await expect(card.locator("[data-verdict]")).toHaveText(new RegExp(`^${String(o.verdict)} on ${on[id] ?? ""}$`, "i"));
      // The verdict's reason is one click away, on the verdict itself.
      await card.locator("[data-verdict]").click();
      const why = page.getByRole("dialog", { name: `Why ${String(o.verdict).replace(/_/g, " ")}` });
      await expect(why).toContainText(String(o.verdict_reason));
      await page.keyboard.press("Escape");
      await expect(why).toBeHidden();
    }
    // Simulated is said once; no sample data is on the screen.
    await expect(main.getByText(/simulated/i)).toHaveCount(1);
    await expect(page.locator("[data-copy]").first()).toContainText("Your copy");
  });

  test("the whole-building result sits beside I1, and the real-meter sentence shows where the store says so", async ({ page }) => {
    await open(page, "/savings");
    const i1 = page.locator('[data-fix="I1"]');
    const whole = i1.locator('[data-whole="I1"]');
    await expect(whole).toContainText(int(Number(store.I1?.whole_building_saved_kwh) * (Number(store.I1?.saved_kwh_elec) / Number(store.I1?.saved_kwh))));
    // "Why the numbers differ" opens the one sentence that says why the building reads less than the unit.
    const note = whole.locator("[data-whole-note]");
    await expect(note).toBeHidden();
    await whole.getByRole("button", { name: "Why the numbers differ" }).click();
    await expect(note).toContainText(/^The building meter reads [\d,]+ kWh less: each meter has its own baseline/);
    // I1's headline range excludes zero on real meters; its building line includes it.
    expect(store.I1?.real_includes_zero).toBe(false);
    expect(store.I1?.whole_building_real_includes_zero).toBe(true);
    await expect(i1.locator("[data-real-meters]")).toHaveCount(1);
    // One short line per meter; the range, what it is calibrated on and its source open behind it.
    await expect(whole.locator("[data-real-meters]")).toHaveText(/, on real meters: range includes zero$/);
    const detail = whole.locator("[data-real-meters-detail]");
    await expect(detail).toBeHidden();
    await whole.getByRole("button", { name: /, on real meters: range includes zero$/ }).click();
    await expect(detail).toContainText(/calibrated on 93 real meters whose baseline meets Guideline 14/);
    await expect(detail).toContainText("could not be told from a normal year");
    await expect(detail.getByRole("button", { name: /^Source of real meters: proofs\.json$/ })).toBeVisible();
    // I2 is measured at the building: the headline carries the line, and there is no second one.
    expect(store.I2?.real_includes_zero).toBe(true);
    const i2 = page.locator('[data-fix="I2"]');
    await expect(i2.locator("[data-whole]")).toHaveCount(0);
    await expect(i2.locator("[data-real-meters]")).toHaveText(/, on real meters: range includes zero$/);
  });

  test("the plan opens with its meter, periods, window, model, range and frozen version", async ({ page }) => {
    await open(page, "/savings");
    const plan = page.locator('[data-plan="I1"]');
    await expect(plan).toBeHidden();
    await page.locator('[data-fix="I1"]').getByRole("button", { name: /^The plan, frozen at approval/ }).click();
    await expect(plan).toBeVisible();
    for (const word of ["Meter", "Baseline", "Reporting", "Window", "Model", "Range", "Frozen"]) await expect(plan.getByText(word, { exact: true })).toBeVisible();
    await expect(plan).toContainText("LH-AHU-2-M-CHW");
    await expect(plan).toContainText("Break 07:00-15:00");
    await expect(plan).toContainText(String(store.I1?.plan_digest));
    await expect(plan).toContainText(/held the true saving of zero on \d+ of \d+ no-fix units/);
    await expect(plan).toContainText(/on 213 real meters/);
  });

  test("the year chart draws each fix's days, with Ramadan and breaks shaded and keyed", async ({ page }) => {
    await open(page, "/savings");
    const chart = page.locator('[data-chart="I1"]');
    await expect(chart.locator("svg").first()).toBeVisible();
    await expect(chart.getByText("Electricity for cooling a day, kWh")).toBeVisible();
    expect(await chart.locator("svg rect").count()).toBeGreaterThan(5);
    expect(await chart.locator("svg path").count()).toBeGreaterThan(1);
    await expect(chart.locator("[data-shade]")).toHaveText(["Ramadan", "Break"]);
    const days = Number(await chart.locator("[data-days]").getAttribute("data-days"));
    expect(days).toBeGreaterThan(100);
    await expect(page.locator('[data-chart="I2"] [data-shade]')).toHaveText(["Ramadan", "Break"]);
  });

  test("an approved fix waits for measurement, from the visitor's copy", async ({ page }) => {
    await open(page, "/today?list=all");
    const card = page.locator('article[data-card="C-zone_overcooled_unscheduled:LH-L1-Z1:20251217T0600"]');
    await card.getByRole("link", { name: "Review" }).click();
    await page.getByRole("button", { name: /^Approve/ }).click();
    await expect(page.getByRole("status").filter({ hasText: "Approved" }).first()).toBeVisible();
    // A hash change keeps this page's copy, with the approval in it.
    await page.evaluate(() => {
      window.location.hash = "#/savings?tour=0&theme=dark";
    });
    await expect(page.locator("[data-waiting]")).toHaveCount(1);
    await expect(page.locator("[data-waiting]")).toContainText(/Measuring since|Waiting/);
  });

  test("the hotel's fix is measured on its own air unit, and its building meter is shown without a range", async ({ page }) => {
    const hotel = outcomes(HOTEL_BUNDLE);
    expect(Object.keys(hotel)).toEqual(["I3"]);
    const o = hotel.I3 ?? {};
    await open(page, "/savings?site=hotel");
    const card = page.locator('[data-fix="I3"]');
    await expect(card.locator('[data-headline="I3"] [data-headline-value]')).toHaveText(`${int(Number(o.saved_kwh_elec))}\u00a0kWh`);
    await expect(card.locator("[data-range]")).toContainText(`${int(Number(o.ci_low_cal_elec))} to ${int(Number(o.ci_high_cal_elec))}`);
    // Verified on its own unit's meter, which the real-meter line under it does not contradict.
    await expect(card.locator("[data-verdict]")).toHaveText(new RegExp(`^${String(o.verdict)} on the unit's meter$`, "i"));
    // The building meter has too few no-fix units to calibrate a range, and reads the other way: the page says both.
    expect(o.whole_building_ci_low_cal).toBeUndefined();
    const whole = card.locator('[data-whole="I3"]');
    await expect(whole).toContainText("no calibrated range");
    await whole.getByRole("button", { name: "Why the numbers differ" }).click();
    await expect(whole.locator("[data-whole-note]")).toContainText("reads the other way");
    // On real meters both of the hotel's ranges include zero: one short line for each meter, no more.
    expect(o.real_includes_zero).toBe(true);
    expect(o.whole_building_real_includes_zero).toBe(true);
    await expect(card.locator("[data-real-meters]")).toHaveText([/, on real meters: range includes zero$/, /, on real meters: range includes zero$/]);
    await expect(card.locator("[data-real-meters-detail]")).toHaveCount(2);
    for (const detail of await card.locator("[data-real-meters-detail]").all()) await expect(detail).toBeHidden();
    await card.getByRole("button", { name: /^The plan, frozen at approval/ }).click();
    await expect(page.locator('[data-plan="I3"]')).toContainText(String(o.plan_digest));
    await expect(page.locator('[data-plan="I3"]')).toContainText(new RegExp(`on \\d+ of ${String(o.n_calibration)} no-fix units`));
    await expect(page.locator('[data-chart="I3"] svg').first()).toBeVisible();
    await expect(page.getByRole("main")).not.toContainText("Lecture Hall");
  });

  for (const theme of ["dark", "light"] as const) {
    test(`${theme} theme: no axe violations, with the plan open`, async ({ page }) => {
      await open(page, "/savings", { theme });
      await page.locator('[data-fix="I2"]').getByRole("button", { name: /^The plan, frozen at approval/ }).click();
      const violations = (await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze()).violations.map(
        (v) => `${v.id}: ${v.nodes[0]?.target.join(" ") ?? ""}`,
      );
      expect(violations).toEqual([]);
    });
  }
});
