import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const web = (path: string) => fileURLToPath(new URL(`../../${path}`, import.meta.url));

interface WebManifest {
  name: string;
  short_name: string;
  start_url: string;
  scope: string;
  display: string;
  background_color: string;
  theme_color: string;
  icons: { src: string; sizes: string; type: string }[];
}

describe("the web app manifest", () => {
  const manifest = JSON.parse(readFileSync(web("public/manifest.webmanifest"), "utf8")) as WebManifest;
  const html = readFileSync(web("index.html"), "utf8");

  it("is linked from the page, relative to it, so the app installs from any path it is served at", () => {
    expect(html).toContain('<link rel="manifest" href="./manifest.webmanifest" />');
    expect([manifest.start_url, manifest.scope]).toEqual(["./", "./"]);
    expect(manifest.display).toBe("standalone");
  });

  it("takes its colours from the dark theme's tokens, as the page's theme colour does", () => {
    const bg = /--bg:\s*(#[0-9a-f]{6})/i.exec(readFileSync(web("src/styles/tokens.css"), "utf8"))?.[1];
    expect(bg).toBeDefined();
    expect([manifest.background_color, manifest.theme_color]).toEqual([bg, bg]);
    expect(html).toContain(`<meta name="theme-color" content="${bg ?? ""}" />`);
  });

  it("names icons that exist: the favicon, and the two sizes an install asks for", () => {
    for (const icon of manifest.icons) expect(existsSync(web(`public/${icon.src}`)), icon.src).toBe(true);
    expect(manifest.icons.map((i) => i.sizes)).toEqual(["any", "192x192", "512x512"]);
  });
});
