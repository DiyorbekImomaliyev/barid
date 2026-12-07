/**
 * The measurement report of each measured fix, on both sites: one click from Savings, its figures equal to the
 * Outcome and the plan the bundle's graph holds (read from `nodes.jsonl`, never typed), a source under every part,
 * and on paper the report alone.
 */
import AxeBuilder from "@axe-core/playwright";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, open, test } from "./fixtures";

const nf = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
const int = (n: number) => nf.format(Math.round(n)).replace("-", "−");
const one = (n: number) => n.toLocaleString("en-GB", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const two = (n: number) => n.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

type Props = Record<string, number | string | boolean | null | string[]>;

/** Each measured fix's Outcome and its Intervention as the bundle's graph holds them. */
function fixes(site: string): Record<string, { o: Props; i: Props }> {
  const nodes = readFileSync(join(process.cwd(), "public", "data", site, "nodes.jsonl"), "utf8")
    .split("\n")
    .filter(Boolean)
    .map((l) => JSON.parse(l) as { id: string; labels: string[]; props: Props });
  const found: Record<string, { o: Props; i: Props }> = {};
  for (const n of nodes.filter((x) => x.labels.includes("Outcome"))) {
    const id = n.id.replace(/-outcome$/, "");
    const i = nodes.find((x) => x.id === id);
    if (i) found[id] = { o: n.props, i: i.props };
  }
  return found;
}

const SITES = [
  { site: "qa-doh-campus", route: "/savings", ids: ["I1", "I2"] },
  { site: "qa-doh-hotel", route: "/savings?site=hotel", ids: ["I3"] },
];

for (const { site, route, ids } of SITES) {
  const store = fixes(site);
  test.describe(`The measurement report on ${site}`, () => {
    test("every measured fix has one, and the store holds no other", () => {
      expect(Object.keys(store).sort()).toEqual(ids);
    });

    for (const id of ids) {
      test(`${id}: one click from Savings; its figures are the store's, each part names its source`, async ({ page }) => {
        const { o, i } = store[id] ?? { o: {}, i: {} };
        await open(page, route);
        await page.locator(`[data-report-link="${id}"]`).click();
        const report = page.locator(`[data-report="${id}"]`);
        await expect(report).toBeVisible();
        await expect(report.getByRole("heading", { level: 1 })).toHaveText(String(i.title));
        await expect(report.locator("[data-part]")).toHaveCount(o.whole_building_meter ? 9 : 8, { timeout: 15_000 });

        // The saving in electricity and its range, and the same on the meter in its own unit.
        await expect(report.locator('[data-row="kwh"]')).toHaveText(`${int(Number(o.saved_kwh_elec))}\u00a0kWh`);
        await expect(report.locator('[data-row="range"]')).toHaveText(`${int(Number(o.ci_low_cal_elec))} to ${int(Number(o.ci_high_cal_elec))}\u00a0kWh`);
        await expect(report.locator('[data-row="thermal"]')).toHaveText(
          `${int(Number(o.saved_kwh))}\u00a0kWh of cooling, likely ${int(Number(o.ci_low_cal))} to ${int(Number(o.ci_high_cal))}`,
        );
        await expect(report.locator('[data-row="verdict"]')).toContainText(String(o.verdict_reason));

        // The baseline's fit, named as the catalogue names it.
        await expect(report.locator('[data-row="cv_rmse"]')).toHaveText(`${one(Number(o.cv_rmse))}\u00a0%`);
        await expect(report.locator('[data-row="nmbe"]')).toHaveText(`${two(Number(o.nmbe))}\u00a0%`);
        await expect(report.locator('[data-row="g14"]')).toHaveText(o.baseline_meets_g14 ? "Yes" : "No");
        await expect(report.locator('[data-row="fsu"]')).toHaveText(two(Number(o.fsu_68)));
        await expect(report.getByText("Baseline CV(RMSE), n - p", { exact: true })).toBeVisible();

        // The periods the plan froze, and the meter.
        const plan = JSON.parse(String(i.mv_plan)) as { baseline: [string, string]; reporting: [string, string]; meter: string };
        const day = (s: string) => new Date(`${s}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }).replace("Sept", "Sep");
        await expect(report.locator('[data-row="baseline"]')).toHaveText(`${day(plan.baseline[0])} to ${day(plan.baseline[1])}`);
        await expect(report.locator('[data-row="reporting"]')).toHaveText(`${day(plan.reporting[0])} to ${day(plan.reporting[1])}`);
        await expect(report.locator('[data-row="meter"]')).toContainText(plan.meter);

        // On real meters: the same saving's range, and what it says when it includes zero.
        const toElec = Number(o.saved_kwh_elec) / Number(o.saved_kwh);
        const real = (x: unknown) => int(Math.round(Number(x) * toElec * 10) / 10);
        await expect(report.locator('[data-row="real-range"]')).toHaveText(`${real(o.ci_low_real)} to ${real(o.ci_high_real)}\u00a0kWh`);
        await expect(report.locator('[data-row="real-reading"]')).toHaveText(o.real_includes_zero ? /^Includes zero/ : /^Stays above zero/);

        // Under every part, the query run on the copy or the committed file.
        for (const part of await report.locator("[data-part]").all()) await expect(part.locator("[data-source]")).toContainText(/web_savings_outcomes|mv_outcomes|reports\//);
        await expect(report.locator('[data-part="saving"] [data-source]')).toContainText(String(o.calibration_report));
        await expect(report.locator('[data-part="real"] [data-source]')).toContainText("reports/mv/calibration/bdg2_calibration.json");
        await expect(report.locator('[data-part="days"] [data-source]')).toContainText(`reports/mv/${site === "qa-doh-hotel" ? "hotel" : "campus"}_${id}_daily.csv`);
        await expect(report.locator('[data-part="model"] [data-source]')).toContainText(/mv_outcomes on your copy \(sha256:[0-9a-f]{6}…[0-9a-f]{4}\)/);
      });
    }

    test("on paper, the report is all there is; the page around it and its buttons are left off", async ({ page, isMobile }) => {
      test.skip(isMobile, "Paper has one width.");
      await open(page, `${route}${route.includes("?") ? "&" : "?"}report=${ids[0] ?? ""}`);
      const report = page.locator("[data-report]");
      await expect(report.locator('[data-row="cv_rmse"]')).toBeVisible({ timeout: 15_000 });
      await page.emulateMedia({ media: "print" });
      await expect(report).toBeVisible();
      await expect(page.getByRole("navigation").first()).toBeHidden();
      await expect(page.getByRole("button", { name: "Print or save as PDF" })).toBeHidden();
      await expect(page.getByRole("button", { name: "Ask Barid" })).toBeHidden();
      // The sheet runs onto as many pages as it needs: nothing around it clips it to one screen.
      const height = await report.evaluate((el) => el.getBoundingClientRect().height);
      expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBeGreaterThanOrEqual(height);
    });

    test("the report has no axe violations, on its light sheet", async ({ page }) => {
      await open(page, `${route}${route.includes("?") ? "&" : "?"}report=${ids[0] ?? ""}`);
      await expect(page.locator('[data-report] [data-row="cv_rmse"]')).toBeVisible({ timeout: 15_000 });
      const violations = (await new AxeBuilder({ page }).include("[data-report-page]").withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze()).violations.map(
        (v) => `${v.id}: ${v.nodes[0]?.target.join(" ") ?? ""}`,
      );
      expect(violations).toEqual([]);
    });
  });
}
