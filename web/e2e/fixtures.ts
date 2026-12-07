import { expect, test as base, type Page } from "@playwright/test";

/**
 * On a machine with no GPU, Chromium draws WebGL in software and logs a driver performance note when the 3D view
 * reads pixels back. It says nothing about the page, so it is the one console message a test lets pass.
 */
const DRIVER_NOTE = "GL Driver Message (OpenGL, Performance";

/** Playwright's own note when it blocks the build's service worker (`serviceWorkers: "block"`): not the page's. */
const WORKER_BLOCKED = "Service Worker registration blocked by Playwright";

/** Every test fails on a console error or warning, and on any uncaught page error. */
export const test = base.extend<{ problems: string[]; elsewhere: string[]; allowLoopback: boolean }>({
  problems: [
    async ({ page }, use) => {
      const problems: string[] = [];
      page.on("console", (m) => {
        const flagged = m.type() === "error" || m.type() === "warning";
        if (flagged && !m.text().includes(DRIVER_NOTE) && !m.text().includes(WORKER_BLOCKED)) problems.push(`console ${m.type()}: ${m.text()}`);
      });
      page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
      await use(problems);
      expect(problems, "console and page problems").toEqual([]);
    },
    { auto: true },
  ],
  /** Only the Live screen's connected mode may ask another origin, and only a live store on this machine. */
  allowLoopback: [false, { option: true }],
  /**
   * Nothing leaves the device: every test fails on a request, from the page, its workers or its service worker, to any
   * origin but the page's own (`docs/threat-model.md`).
   */
  elsewhere: [
    async ({ context, baseURL, allowLoopback }, use) => {
      const own = new URL(baseURL ?? "http://127.0.0.1").origin;
      const elsewhere: string[] = [];
      context.on("request", (r) => {
        const url = new URL(r.url());
        if (url.protocol === "data:" || url.protocol === "blob:" || url.origin === own) return;
        if (allowLoopback && url.protocol === "http:" && ["127.0.0.1", "localhost"].includes(url.hostname)) return;
        elsewhere.push(r.url());
      });
      await use(elsewhere);
      expect(elsewhere, "requests to another origin").toEqual([]);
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
