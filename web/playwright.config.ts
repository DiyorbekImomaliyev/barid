import { defineConfig } from "@playwright/test";

// Each checkout serves its own build on its own port and never reuses a server it did not start:
// a preview left running by another checkout would otherwise answer these tests with its build.
let checkout = 0;
for (const c of process.cwd()) checkout += c.charCodeAt(0);
const PORT = Number(process.env.BARID_E2E_PORT) || 4173 + (checkout % 800);

// The tests run against the production build served by `vite preview`; build first (`npm run build`).
export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  ...(process.env.CI ? { workers: 2 } : {}),
  reporter: process.env.CI ? [["line"], ["html", { open: "never" }]] : "line",
  // A hosted runner (two cores, software WebGL) gets more time for the same checks.
  timeout: process.env.CI ? 150_000 : 45_000,
  expect: { timeout: process.env.CI ? 25_000 : 10_000 },
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    channel: "chromium",
    colorScheme: "dark",
    locale: "en-US",
    timezoneId: "UTC",
    // The build registers a service worker; each spec tests the page itself, and the offline and same-origin specs
    // let the worker run (`test.use({ serviceWorkers: "allow" })`).
    serviceWorkers: "block",
    trace: "retain-on-failure",
  },
  webServer: {
    command: `npx vite preview --host 127.0.0.1 --port ${PORT} --strictPort`,
    url: `http://127.0.0.1:${PORT}`,
    reuseExistingServer: false,
    timeout: 60_000,
  },
  projects: [
    { name: "desktop", use: { viewport: { width: 1440, height: 900 } } },
    // The phone runs the same route, state and axe specs, plus the campus path in phone.spec.ts.
    { name: "phone", use: { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } },
    // The 3D pages with WebGL drawn on the processor (SwiftShader), as on a machine without a graphics card; a pixel
    // ratio of 2 shows that the software path draws at 1.
    {
      name: "software",
      testMatch: /render-mode\.spec\.ts/,
      use: {
        viewport: { width: 1440, height: 900 },
        deviceScaleFactor: 2,
        launchOptions: { args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--disable-gpu-compositing"] },
      },
    },
  ],
});
