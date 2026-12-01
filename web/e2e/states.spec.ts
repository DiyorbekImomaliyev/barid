import { expect, open, test } from "./fixtures";

// Tonight takes ?state=error but ignores stale and offline, and under loading it is a blank page with no busy marker.
const TONIGHT_GAP = "Tonight ignores this forced state: no banner, or (loading) a blank page with no aria-busy";

// Each forced state renders its own view. The loading state never settles, so it is never "ready".
test.describe("forced states", () => {
  for (const route of ["/today", "/tonight"]) {
    test(`${route}?state=loading shows progress and stays unready`, async ({ page }) => {
      test.fixme(route === "/tonight", TONIGHT_GAP);
      await open(page, `${route}?state=loading`, { ready: false });
      await expect(page.locator('[aria-busy="true"]').first()).toBeVisible();
      await expect(page.locator("#root")).not.toHaveAttribute("data-ready", "true");
    });

    test(`${route}?state=error says what failed and offers a retry`, async ({ page }) => {
      await open(page, `${route}?state=error`, { ready: false });
      await expect(page.getByText(/could not load|could not reach/i).first()).toBeVisible();
      await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
    });

    test(`${route}?state=stale keeps the data and warns`, async ({ page }) => {
      test.fixme(route === "/tonight", TONIGHT_GAP);
      await open(page, `${route}?state=stale`);
      await expect(page.getByRole("alert").filter({ hasText: /Showing what it had at/ })).toBeVisible();
    });

    test(`${route}?state=offline keeps the data and says so`, async ({ page }) => {
      test.fixme(route === "/tonight", TONIGHT_GAP);
      await open(page, `${route}?state=offline`);
      await expect(page.getByRole("alert").filter({ hasText: /You are offline/ })).toBeVisible();
    });
  }

  test("/today?state=empty says nothing needs attention", async ({ page }) => {
    await open(page, "/today?state=empty");
    await expect(page.getByText("Nothing needs you this morning")).toBeVisible();
  });
});
