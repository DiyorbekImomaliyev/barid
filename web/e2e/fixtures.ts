import { expect, test as base, type Page } from "@playwright/test";

/** Every test fails on a console error or warning, and on any uncaught page error. */
export const test = base.extend<{ problems: string[] }>({
  problems: [
    async ({ page }, use) => {
      const problems: string[] = [];
      page.on("console", (m) => {
        if (m.type() === "error" || m.type() === "warning") problems.push(`console ${m.type()}: ${m.text()}`);
      });
      page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
      await use(problems);
      expect(problems, "console and page problems").toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };

export type Theme = "dark" | "light";

/** Open a hash route with the first-run tour off and the theme fixed, then wait until the first figures are drawn. */
export async function open(page: Page, route: string, opts: { theme?: Theme; ready?: boolean } = {}) {
  const [path, query = ""] = route.split("?");
  const params = new URLSearchParams(query);
  params.set("tour", "0");
  params.set("theme", opts.theme ?? "dark");
  await page.goto(`/#${path}?${params.toString()}`);
  if (opts.ready !== false) await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: 25_000 });
}

/** The seven places of the rail (the home reads Today on the campus, Tonight on the hotel). */
export const CAMPUS_PLACES = ["/today", "/explore", "/charts", "/savings", "/audit", "/settings", "/help"] as const;
export const HOTEL_PLACES = [
  "/tonight",
  "/explore?site=hotel",
  "/charts?site=hotel",
  "/savings?site=hotel",
  "/audit?site=hotel",
  "/settings",
  "/help",
] as const;
