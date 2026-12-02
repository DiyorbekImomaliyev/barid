import { expect, test as base, type Page } from "@playwright/test";

/**
 * On a machine with no GPU, Chromium draws WebGL in software and logs a driver performance note when the 3D view
 * reads pixels back. It says nothing about the page, so it is the one console message a test lets pass.
 */
const DRIVER_NOTE = "GL Driver Message (OpenGL, Performance";

/** Every test fails on a console error or warning, and on any uncaught page error. */
export const test = base.extend<{ problems: string[] }>({
  problems: [
    async ({ page }, use) => {
      const problems: string[] = [];
      page.on("console", (m) => {
        const flagged = m.type() === "error" || m.type() === "warning";
        if (flagged && !m.text().includes(DRIVER_NOTE)) problems.push(`console ${m.type()}: ${m.text()}`);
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

/**
 * How long a page may take to load its store and draw its first figures. A hosted runner has two cores and no GPU, so
 * it gets more time for the same checks; how fast the page is, is Lighthouse's question, not these tests'.
 */
export const READY_MS = process.env.CI ? 90_000 : 25_000;

/** Open a hash route with the first-run tour off and the theme fixed, then wait until the first figures are drawn. */
export async function open(page: Page, route: string, opts: { theme?: Theme; ready?: boolean } = {}) {
  const [path, query = ""] = route.split("?");
  const params = new URLSearchParams(query);
  params.set("tour", "0");
  params.set("theme", opts.theme ?? "dark");
  await page.goto(`/#${path}?${params.toString()}`);
  if (opts.ready !== false) await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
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
