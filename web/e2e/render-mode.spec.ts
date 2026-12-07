/**
 * The 3D views on a machine without a graphics card. The "software" project launches Chromium with WebGL drawn by
 * SwiftShader on the processor, as on GitHub's runners, a virtual machine or a remote desktop: there the views stay 3D,
 * draw lighter (pixel ratio 1, no multisampling) and never hold up the page. With a graphics card the same views keep
 * their full quality; without WebGL, or with `?webgl=off`, both views stand in at once with the same hooks.
 */
import type { Locator, Page } from "@playwright/test";

import { expect, open, READY_MS, test } from "./fixtures";

/** The Lecture Hall unit's card, which Review opens on. */
const CLASSROOMS = "C-zone_overcooled_unscheduled:LH-L1-Z1:20251217T0600";

const onProject = (name: string) => test.info().project.name === name;

/** Whether this run already forces WebGL onto the processor for every project. */
const softwareLaunch = () => (test.info().project.use.launchOptions?.args ?? []).some((a) => a.includes("swiftshader"));

/** When the page said it was ready, and when the scene drew its first frame (ms from navigation). */
async function recordOrder(page: Page) {
  await page.addInitScript(() => {
    const seen: { ready?: number; drawn?: number } = {};
    (window as unknown as { __order: typeof seen }).__order = seen;
    new MutationObserver(() => {
      if (seen.ready === undefined && document.getElementById("root")?.dataset.ready === "true") seen.ready = performance.now();
      if (seen.drawn === undefined && document.querySelector('[data-scene="drawn"]')) seen.drawn = performance.now();
    }).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-ready", "data-scene"] });
  });
}

const order = (page: Page) => page.evaluate(() => (window as unknown as { __order: { ready?: number; drawn?: number } }).__order);

/** The drawing buffer against the canvas's CSS size (the pixel ratio), and whether the context multisamples. */
function canvasOf(view: Locator) {
  return view.locator("canvas").evaluate((c: HTMLCanvasElement) => ({
    ratio: Math.round((c.width / c.clientWidth) * 10) / 10,
    antialias: c.getContext("webgl2")?.getContextAttributes()?.antialias ?? null,
  }));
}

/** Tags the canvas, so a later check can tell the same scene from a new one. */
const tag = (view: Locator) =>
  view.locator("canvas").evaluate((c) => {
    c.dataset.probe = "kept";
  });

test.describe("3D without a graphics card", () => {
  test.beforeEach(() => {
    test.skip(!onProject("software"), "Runs where Chromium draws WebGL in software.");
  });

  test("Tonight is ready before the tower, which draws lighter and picks a floor in 3D", async ({ page }) => {
    await recordOrder(page);
    await open(page, "/tonight");
    const region = page.getByRole("region", { name: "Tower" });
    await expect(region).toHaveAttribute("data-bands", /^\d+( \d+)*$/);
    const view = region.locator("[data-render-mode]");
    await expect(view).toHaveAttribute("data-render-mode", "software");
    await expect(view).toHaveAttribute("data-scene", "drawn", { timeout: READY_MS });
    const seen = await order(page);
    expect(seen.ready, "page ready").toBeDefined();
    expect(seen.drawn ?? 0, "the tower draws after the page is ready").toBeGreaterThanOrEqual(seen.ready ?? Infinity);
    expect(await canvasOf(view)).toEqual({ ratio: 1, antialias: false });
    // A click in the tower opens the floor under it, on the same renderer.
    await tag(view);
    await view.locator("canvas").click();
    await expect(page.locator('[data-panel="floor"]')).toContainText(/Floor \d+/);
    await expect(view.locator('canvas[data-probe="kept"]')).toHaveCount(1);
    await expect(view).toHaveAttribute("data-scene", "drawn");
  });

  test("Explore draws the campus lighter, keeps its scene for a new hour and follows the floor stepper", async ({ page }) => {
    await recordOrder(page);
    await open(page, "/explore");
    const view = page.locator('[data-render-mode="software"]');
    await expect(view).toHaveAttribute("data-scene", "drawn", { timeout: READY_MS });
    const seen = await order(page);
    expect(seen.drawn ?? 0, "the campus draws after the page is ready").toBeGreaterThanOrEqual(seen.ready ?? Infinity);
    expect(await canvasOf(view)).toEqual({ ratio: 1, antialias: false });
    // Another hour restyles the scene in place: no new WebGL context.
    await tag(view);
    const slider = page.getByRole("slider", { name: "Time", exact: true });
    const before = await slider.getAttribute("aria-valuenow");
    await slider.focus();
    await page.keyboard.press("ArrowLeft");
    await expect(slider).not.toHaveAttribute("aria-valuenow", before ?? "");
    await expect(view.locator('canvas[data-probe="kept"]')).toHaveCount(1);
    // The stepper opens the floor above, and the model says so.
    const canvas = view.locator("canvas");
    const label = (await canvas.getAttribute("aria-label")) ?? "";
    expect(label).toContain("Open floor:");
    await page.getByRole("button", { name: "Floor up" }).click();
    await expect(canvas).not.toHaveAttribute("aria-label", label);
    await expect(canvas).toHaveAttribute("aria-label", /Open floor: /);
    await expect(view.locator('canvas[data-probe="kept"]')).toHaveCount(1);
  });

  for (const [name, route] of [
    ["Today", "/today"],
    ["Review", `/findings/${encodeURIComponent(CLASSROOMS)}/review`],
  ] as const) {
    test(`${name} is ready before its campus model, which draws lighter`, async ({ page }) => {
      await recordOrder(page);
      await open(page, route);
      const view = page.locator('[data-render-mode="software"]');
      await expect(view).toHaveAttribute("data-scene", "drawn", { timeout: READY_MS });
      const seen = await order(page);
      expect(seen.drawn ?? 0).toBeGreaterThanOrEqual(seen.ready ?? Infinity);
      expect(await canvasOf(view)).toEqual({ ratio: 1, antialias: false });
    });
  }
});

test.describe("3D with a graphics card", () => {
  test.use({ deviceScaleFactor: 2 });
  test.beforeEach(() => {
    test.skip(!onProject("desktop") || softwareLaunch(), "The desktop project, with its normal launch.");
    test.skip(Boolean(process.env.CI), "GitHub's runners have no graphics card: there the normal launch draws in software too.");
  });

  test("Tonight and Explore keep full quality: the screen's pixel ratio and multisampling", async ({ page }) => {
    await open(page, "/tonight");
    const tower = page.getByRole("region", { name: "Tower" }).locator("[data-render-mode]");
    await expect(tower).toHaveAttribute("data-render-mode", "full");
    await expect(tower).toHaveAttribute("data-scene", "drawn", { timeout: READY_MS });
    expect(await canvasOf(tower)).toEqual({ ratio: 2, antialias: true });
    // Tonight sets the site to the hotel and Explore keeps it; the campus model is asked for by name.
    await open(page, "/explore?site=campus");
    const twin = page.locator('[data-render-mode="full"]');
    await expect(twin).toHaveAttribute("data-scene", "drawn", { timeout: READY_MS });
    expect(await canvasOf(twin)).toEqual({ ratio: 2, antialias: true });
  });
});

test.describe("3D turned off", () => {
  test.beforeEach(() => {
    test.skip(!onProject("desktop"), "One run is enough: no WebGL is drawn.");
  });

  test("with ?webgl=off both views stand in at once, with the same hooks and no canvas", async ({ page }) => {
    await open(page, "/tonight?webgl=off");
    const region = page.getByRole("region", { name: "Tower" });
    await expect(region.locator("[data-render-mode]")).toHaveAttribute("data-render-mode", "flat");
    await expect(region).toHaveAttribute("data-bands", /^\d+( \d+)*$/);
    await expect(region.getByText("3D is not available on this device.")).toBeVisible();
    await expect(page.locator("canvas")).toHaveCount(0);
    await open(page, "/explore?webgl=off&site=campus");
    const strip = page.getByRole("group", { name: /^3D model of QA-DOH Campus/ });
    await expect(strip).toHaveAttribute("data-render-mode", "flat");
    await expect(page.locator("canvas")).toHaveCount(0);
  });
});
