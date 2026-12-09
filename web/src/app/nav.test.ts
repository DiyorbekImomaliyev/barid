import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import type { Site } from "@/data/prefs";

import { LIVE_SITES } from "./nav";

const BUNDLE: Readonly<Record<Site, string>> = { campus: "qa-doh-campus", hotel: "qa-doh-hotel" };

const manifest = (site: Site) =>
  JSON.parse(readFileSync(fileURLToPath(new URL(`../../public/data/${BUNDLE[site]}/manifest.json`, import.meta.url)), "utf8")) as { files: Record<string, string> };

describe("the sites the site menu offers Live on", () => {
  it("are exactly the sites whose bundle carries a recorded run of the live twin", () => {
    const recorded = (Object.keys(BUNDLE) as Site[]).filter((site) => Boolean(manifest(site).files.live));
    expect([...LIVE_SITES].sort()).toEqual(recorded.sort());
    expect(LIVE_SITES).toEqual(["campus"]);
  });
});
