/**
 * The first view: each route draws from the answers the export computed for the runs it makes before it is ready
 * (`queries/first-view.json`, answered in each bundle's `first-view.json`), while the visitor's copy opens.
 *
 * The list is the runs the routes make while their copy opens, as they make them: `BARID_RECORD_FIRST_VIEW=1 npx
 * playwright test first-view --project=desktop` writes it again. Otherwise a route whose screen waits for a run the list
 * lacks fails, and so does a listed run no route makes before its copy has confirmed the first view.
 */
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import type { Page } from "@playwright/test";

import { CAMPUS_PLACES, expect, HOTEL_PLACES, open, READY_MS, test } from "./fixtures";

const LIST = fileURLToPath(new URL("../../queries/first-view.json", import.meta.url));
const RECORD = process.env.BARID_RECORD_FIRST_VIEW === "1";

interface Run {
  query: string;
  params: Record<string, unknown>;
}
type Runs = Record<string, Run[]>;

/** Canonical JSON, keys sorted: how a run is keyed in the browser too (`data/cache.ts`). */
function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>).sort(([a], [b]) => a.localeCompare(b));
    return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${canonical(v)}`).join(",")}}`;
  }
  return JSON.stringify(value === undefined ? null : value);
}
const key = (r: Run) => `${r.query} ${canonical(r.params)}`;

/** Hold every request for the engine's binary until `release` is called: the copy cannot open before. */
async function holdEngine(page: Page): Promise<() => void> {
  let release: () => void = () => undefined;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(/relate_bg-[^/]*\.wasm$/, async (route) => {
    await held;
    await route.continue();
  });
  return release;
}

const ASSETS = fileURLToPath(new URL("../dist/assets/", import.meta.url));
/** The built chunk that exports the worker client. */
const CLIENT = readdirSync(ASSETS).find((f) => f.endsWith(".js") && readFileSync(join(ASSETS, f), "utf8").includes(" as RelateClient}"));

/** Approve the campus copy's first new card through the worker client, as the views' API does; its id. */
async function approveOne(page: Page): Promise<string> {
  expect(CLIENT, "the build has the worker client").toBeTruthy();
  return page.evaluate(async (chunk) => {
    interface Client {
      openCopy(manifest: unknown, base: string, onProgress: () => void): Promise<unknown>;
      applyToCopy(command: unknown): Promise<{ result: { status: string } }>;
      runOnCopy(query: string, params: unknown): Promise<{ rows: { id: string; state: string }[] }>;
      dispose(): void;
    }
    const { RelateClient } = (await import(new URL(`assets/${chunk}`, document.baseURI).href)) as { RelateClient: new () => Client };
    const base = new URL("data/qa-doh-campus/", document.baseURI).href;
    const client = new RelateClient();
    try {
      await client.openCopy(await (await fetch(new URL("manifest.json", base))).json(), base, () => undefined);
      const { rows } = await client.runOnCopy("agent_inbox", { building: null, limit: 500 });
      const target = rows.find((r) => r.state === "new")?.id ?? "";
      const command = { id: "e2e-first-view", kind: "approve", target, role: "facility-manager", at: "2026-12-01T09:00:00Z" };
      if ((await client.applyToCopy(command)).result.status !== "applied") throw new Error("the approval was not applied");
      return target;
    } finally {
      client.dispose();
    }
  }, CLIENT ?? "");
}

/** The moments `#root` first says the screen is ready and the copy has confirmed the first view, kept by the page. */
function watchReady() {
  const w = window as unknown as { __readyAt?: number; __copyAt?: number };
  const look = () => {
    const root = document.getElementById("root");
    if (!root) return void requestAnimationFrame(look);
    new MutationObserver(() => {
      if (root.dataset.ready === "true") w.__readyAt ??= performance.now();
      if (root.dataset.copy === "confirmed") w.__copyAt ??= performance.now();
    }).observe(root, { attributes: true, attributeFilter: ["data-ready", "data-copy"] });
  };
  look();
}

interface Made {
  site: string;
  run: Run;
  /** Before the screen was ready, or after it but before the copy confirmed the first view. */
  first: boolean;
}

/** The catalogue runs a route asked for until its copy confirmed the first view, by site. */
async function runsWhileTheCopyOpens(page: Page, route: string): Promise<Made[]> {
  await page.addInitScript(watchReady);
  await open(page, route);
  // A route that reads no copy (Settings, Help) has nothing to wait for.
  await page
    .waitForFunction(() => document.getElementById("root")?.dataset.copy === "confirmed" || !performance.getEntriesByName("barid:run").length, null, {
      timeout: READY_MS,
    })
    .catch(() => undefined);
  return page.evaluate(() => {
    const w = window as unknown as { __readyAt?: number; __copyAt?: number };
    const readyAt = w.__readyAt ?? performance.now();
    const copyAt = w.__copyAt ?? performance.now();
    return performance
      .getEntriesByName("barid:run")
      .filter((m) => m.startTime <= Math.max(readyAt, copyAt))
      .map((m) => {
        const d = (m as PerformanceMark).detail as { site: string; query: string; params: Record<string, unknown> };
        return { site: d.site, run: { query: d.query, params: d.params }, first: m.startTime <= readyAt };
      });
  });
}

test.describe("the first view", () => {
  test.beforeEach(() => {
    test.skip(test.info().project.name !== "desktop", "One run is enough: the routes ask the same on every project.");
  });

  for (const route of ["/today", "/tonight"]) {
    test(`${route} draws its first view before the engine is open, and the copy confirms it`, async ({ page }) => {
      const release = await holdEngine(page);
      await open(page, route);
      await expect(page.locator("#root")).not.toHaveAttribute("data-copy", "confirmed");
      release();
      await expect(page.locator("#root")).toHaveAttribute("data-copy", "confirmed", { timeout: READY_MS });
    });
  }

  test("a copy holding a command of the visitor's waits for the engine instead of showing the first view", async ({ page }) => {
    await open(page, "/settings");
    const target = await approveOne(page);
    const release = await holdEngine(page);
    await page.goto("about:blank");
    await open(page, "/today", { ready: false });
    // The bundle's first view would show the card as new; only the copy knows it is approved.
    await page.waitForTimeout(3000);
    await expect(page.locator("#root")).not.toHaveAttribute("data-ready", "true");
    release();
    await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
    expect(target).not.toBe("");
  });

  test("lists every run a route makes before its screen is ready, and no other", async ({ page }) => {
    test.setTimeout(READY_MS * 4);
    const made: Record<string, Map<string, Run>> = {};
    const unlisted: string[] = [];
    const listed: Runs = RECORD ? {} : (JSON.parse(readFileSync(LIST, "utf8")) as { sites: Runs }).sites;
    const listedKeys = new Map(Object.entries(listed).map(([site, runs]) => [site, new Set(runs.map(key))]));
    for (const route of [...CAMPUS_PLACES, ...HOTEL_PLACES]) {
      const tab = await page.context().newPage();
      for (const { site, run, first } of await runsWhileTheCopyOpens(tab, route)) {
        (made[site] ??= new Map()).set(key(run), run);
        if (first && !RECORD && !listedKeys.get(site)?.has(key(run))) unlisted.push(`${route} (${site}): ${key(run)}`);
      }
      await tab.close();
    }
    if (RECORD) {
      const sites = Object.fromEntries(
        Object.entries(made)
          .sort(([a], [b]) => a.localeCompare(b))
          .map(([site, runs]) => [site, [...runs.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([, run]) => run)]),
      );
      writeFileSync(LIST, JSON.stringify({ format: 1, sites }, null, 2) + "\n");
      return;
    }
    expect(unlisted, "runs a route makes before it is ready that queries/first-view.json lacks").toEqual([]);
    const unused = Object.entries(listed).flatMap(([site, runs]) => runs.filter((r) => !made[site]?.has(key(r))).map((r) => `${site}: ${key(r)}`));
    expect(unused, "runs queries/first-view.json lists that no route makes").toEqual([]);
  });
});
