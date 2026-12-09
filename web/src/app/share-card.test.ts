import { readFileSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const html = readFileSync(fileURLToPath(new URL("../../index.html", import.meta.url)), "utf8");
const IMAGE = fileURLToPath(new URL("../../public/social.png", import.meta.url));
const SITE = "https://diyorbekimomaliyev.github.io/barid/";

const meta = (key: string) => new RegExp(`<meta\\s+(?:property|name)="${key}"\\s+content="([^"]+)"`).exec(html)?.[1];

describe("the card a shared link shows", () => {
  it("names the app, says what it does and points at the live site", () => {
    expect(meta("og:type")).toBe("website");
    expect(meta("og:title")).toMatch(/^Barid/);
    expect(meta("og:description")?.length).toBeGreaterThan(40);
    expect(meta("og:url")).toBe(SITE);
    expect(meta("og:image")).toBe(`${SITE}social.png`);
    expect(meta("twitter:card")).toBe("summary_large_image");
  });

  it("ships its picture at 1200 by 630, under 400 kB", () => {
    const png = readFileSync(IMAGE);
    expect(png.subarray(1, 4).toString("ascii")).toBe("PNG");
    // The IHDR chunk follows the 8-byte signature and its own 8-byte header: width, then height.
    expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([1200, 630]);
    expect([meta("og:image:width"), meta("og:image:height")]).toEqual(["1200", "630"]);
    expect(statSync(IMAGE).size).toBeLessThan(400_000);
  });
});
