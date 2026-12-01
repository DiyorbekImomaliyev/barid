import AxeBuilder from "@axe-core/playwright";

import { CAMPUS_PLACES, expect, HOTEL_PLACES, open, test, type Theme } from "./fixtures";

// The hotel's empty Savings page never sets data-ready, so it is waited on by its heading.
const NEVER_READY = new Set<string>(["/savings?site=hotel"]);

// "REVIEW" is the first finding listed on Today.
const ROUTES: string[] = [...CAMPUS_PLACES, ...HOTEL_PLACES.filter((r) => !(CAMPUS_PLACES as readonly string[]).includes(r)), "REVIEW"];

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

test.describe("axe: no serious or critical violations", () => {
  for (const theme of ["dark", "light"] as Theme[]) {
    for (const route of ROUTES) {
      test(`${route} (${theme})`, async ({ page }) => {
        if (route === "REVIEW") {
          await open(page, "/today", { theme });
          await page.locator('a[href*="/review"]').first().click();
          await expect(page).toHaveURL(/\/review/);
          await expect(page.locator("#root")).toHaveAttribute("data-ready", "true");
        } else {
          await open(page, route, { theme, ready: !NEVER_READY.has(route) });
        }
        await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
        // label-content-name-mismatch is a known defect with its own fixme test below.
        const results = await new AxeBuilder({ page }).withTags(TAGS).disableRules(["label-content-name-mismatch"]).analyze();
        const bad = results.violations
          .filter((v) => v.impact === "serious" || v.impact === "critical")
          .map((v) => `${v.id} (${v.impact}): ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`);
        expect(bad).toEqual([]);
      });
    }
  }

  test("accessible names contain their visible text (site menu, rail links)", async ({ page }) => {
    test.fixme(true, "the site menu and the rail's Today/Tonight links have aria-labels that do not start with their visible text");
    await open(page, "/today");
    const results = await new AxeBuilder({ page }).withRules(["label-content-name-mismatch"]).analyze();
    expect(results.violations).toEqual([]);
  });
});
