import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { expect, open, READY_MS, test } from "./fixtures";

/**
 * The Live screen in both modes. Recorded mode plays the campus bundle's `live-run.json` (a real replay of the scene,
 * written by the export). Connected mode polls a real live store: the setup replays the scene through a fresh live
 * twin (`barid live run --replay`) and serves its folder store read-only (`barid stores serve --no-auth`).
 */

const REPO = fileURLToPath(new URL("../../", import.meta.url));
const recording = JSON.parse(readFileSync(new URL("../public/data/qa-doh-campus/live-run.json", import.meta.url), "utf8")) as {
  messages: number;
  scene: { expect: string[] };
  frames: unknown[];
};
const n = (v: number) => v.toLocaleString("en-GB");

/** Requests the page makes to any origin other than its own. */
function elsewhere(page: import("@playwright/test").Page, own: string): string[] {
  const urls: string[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).origin !== own) urls.push(r.url());
  });
  return urls;
}

test.describe("recorded mode", () => {
  test("plays the recorded run, labelled as one, and can pause and restart", async ({ page, baseURL }) => {
    const away = elsewhere(page, new URL(baseURL ?? "").origin);
    await open(page, "/live");
    await expect(page.getByRole("heading", { level: 1, name: "Live twin" })).toBeVisible();
    await expect(page.locator("[data-mode=recorded]")).toHaveText("Recorded run of the live twin, simulated feed");
    await expect(page.getByText(/^Commit [5-9] of /)).toBeVisible({ timeout: 10_000 });
    // It opens with a card already on screen.
    await expect(page.locator("article[data-card]").first()).toBeVisible();
    await page.getByRole("button", { name: "Pause" }).click();
    const at = await page.getByText(/^Commit \d+ of /).textContent();
    await page.waitForTimeout(2_000);
    await expect(page.getByText(/^Commit \d+ of /)).toHaveText(at ?? "");
    await page.getByRole("button", { name: "Restart" }).click();
    await expect(page.getByText(/^Commit 1 of /)).toBeVisible();
    expect(away).toEqual([]);
  });

  test("ends with every reading kept and the scene's card as a normal card", async ({ page }) => {
    await open(page, "/live?frame=last");
    await expect(page.getByText(`Commit ${String(recording.frames.length)} of ${String(recording.frames.length)}`)).toBeVisible();
    await expect(page.locator("[data-counter=readings]")).toContainText(n(recording.messages));
    for (const card of recording.scene.expect) await expect(page.locator(`article[data-card="${card}"]`)).toBeVisible();
    // Each counter's meaning is the catalogue's own, behind a click.
    await page.locator("[data-counter=late]").click();
    await expect(page.getByRole("dialog", { name: "Late" })).toContainText("kept aside and never applied");
  });

  test("refuses an address that is not this machine, before any request", async ({ page, baseURL }) => {
    const away = elsewhere(page, new URL(baseURL ?? "").origin);
    await open(page, "/live?live=http://example.com:7474");
    await expect(page.getByRole("status").filter({ hasText: "Only this machine is asked" })).toBeVisible();
    await expect(page.locator("[data-mode=recorded]")).toBeVisible();
    await page.getByRole("button", { name: "Connect a live store on this machine" }).click();
    await page.getByRole("textbox", { name: "Live store address" }).fill("http://10.0.0.8:7474");
    await page.getByRole("button", { name: "Connect" }).click();
    await expect(page.getByRole("alert")).toContainText("10.0.0.8 is not 127.0.0.1 or localhost");
    expect(away).toEqual([]);
  });

  test("is reached from the site menu", async ({ page }) => {
    await open(page, "/settings");
    await page.getByRole("button", { name: /Change site$/ }).click();
    await page.getByRole("menuitem", { name: /Live twin/ }).click();
    await expect(page).toHaveURL(/#\/live/);
  });

  test("the hotel has no recorded run: its site menu leaves Live out, and its address says so with one way to the campus's", async ({ page }) => {
    await open(page, "/tonight");
    await page.getByRole("button", { name: /Change site$/ }).click();
    await expect(page.getByRole("menuitem", { name: /Portfolio/ })).toBeVisible();
    await expect(page.getByRole("menuitem", { name: /Live twin/ })).toHaveCount(0);
    await page.keyboard.press("Escape");

    await open(page, "/live?site=hotel");
    await expect(page.getByRole("heading", { level: 1, name: "Live twin" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "No live run for the hotel" })).toBeVisible();
    // The campus's run is not played under the hotel's name.
    await expect(page.locator("[data-mode=recorded]")).toHaveCount(0);
    await expect(page.locator("article[data-card]")).toHaveCount(0);
    await page.getByRole("main").getByRole("button", { name: /^Open the campus.s live run$/ }).click();
    await expect(page).toHaveURL(/#\/live\?site=campus/);
    await expect(page.locator("[data-mode=recorded]")).toHaveText("Recorded run of the live twin, simulated feed");
  });
});

/** A free loopback port. */
function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      server.close(() => resolve(typeof address === "object" && address ? address.port : 0));
    });
  });
}

const has = (cmd: string) => spawnSync(cmd, ["--version"], { stdio: "ignore" }).status === 0;
const ENV = { ...process.env, DO_NOT_TRACK: "1", RELATE_AGENT_MODE: "0", UV_NO_SYNC: "1", PYTHONPATH: join(REPO, "src") };

test.describe("connected mode", () => {
  test.describe.configure({ mode: "serial" });
  // The one place a page may ask another origin: the live store on this machine.
  test.use({ allowLoopback: true });
  let work = "";
  let server: ChildProcess | null = null;
  let http = 0;

  test.beforeAll(async () => {
    test.skip(test.info().project.name !== "desktop", "One run is enough: it makes and serves a live store.");
    test.skip(!has("uv") || !has("relate"), "Needs uv and the Relate CLI: the live store is made by `barid live run` from a `relate clone`.");
    test.setTimeout(420_000);
    work = mkdtempSync(join(tmpdir(), "barid-live-e2e-"));
    const replay = join(work, "scene.jsonl");
    const run = (args: string[]) => {
      const done = spawnSync("uv", ["run", "barid", ...args], { cwd: REPO, env: ENV, encoding: "utf8" });
      if (done.status !== 0) throw new Error(`barid ${args.join(" ")} failed: ${done.stderr.slice(-800)}`);
    };
    run(["live", "publish", "--replay", replay]);
    run(["live", "run", "--store", "qa-doh-campus-2025", "--work", join(work, "twin"), "--fresh", "--replay", replay]);
    http = await freePort();
    const bolt = await freePort();
    server = spawn("uv", ["run", "barid", "stores", "serve", join(work, "twin", "qa-doh-campus-2025"), "--no-auth", "--http", String(http), "--bolt", String(bolt)], {
      cwd: REPO,
      env: ENV,
      stdio: ["ignore", "pipe", "pipe"],
    });
    const proc = server;
    await new Promise<void>((resolve, reject) => {
      let out = "";
      const timer = setTimeout(() => reject(new Error(`the live store was not served: ${out.slice(-800)}`)), 120_000);
      const read = (chunk: Buffer) => {
        out += chunk.toString();
        if (out.includes("HTTP Query API")) {
          clearTimeout(timer);
          resolve();
        }
      };
      proc.stdout?.on("data", read);
      proc.stderr?.on("data", read);
      proc.once("exit", () => reject(new Error(`the server stopped: ${out.slice(-800)}`)));
    });
  });

  test.afterAll(() => {
    server?.kill("SIGINT");
    if (work) rmSync(work, { recursive: true, force: true });
  });

  test("polls the live store through the catalogue's statements, and shows its cards", async ({ page, baseURL }) => {
    const own = new URL(baseURL ?? "").origin;
    const live = `http://127.0.0.1:${String(http)}`;
    const urls: string[] = [];
    page.on("request", (r) => urls.push(new URL(r.url()).origin));
    await open(page, `/live?live=${live}`, { ready: false });
    await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
    await expect(page.locator("[data-mode=connected]")).toHaveText(`Connected to 127.0.0.1:${String(http)}`, { timeout: 20_000 });
    await expect(page.locator("[data-counter=readings]")).toContainText(n(recording.messages));
    for (const card of recording.scene.expect) await expect(page.locator(`article[data-card="${card}"]`)).toBeVisible();
    await expect(page.locator("[data-commit-lag]")).not.toHaveText("–");
    await page.getByRole("button", { name: /^Query behind live state/ }).click();
    await expect(page.getByRole("dialog", { name: "Query: Live state" })).toContainText(/answered \d{2}:\d{2}/);
    // Only the page's own origin and the live store on this machine were asked.
    expect([...new Set(urls)].sort()).toEqual([live, own].sort());
  });
});
