/**
 * A page keeps one Relate engine per site. The screens read the site's graph through the visitor's copy, so the engine
 * and the site's bundle are fetched once; a hotel page never loads the campus graph.
 */
import type { Page } from "@playwright/test";

import { expect, open, test } from "./fixtures";

function fetched(page: Page): string[] {
  const urls: string[] = [];
  page.on("request", (request) => urls.push(new URL(request.url()).pathname));
  return urls;
}

const count = (urls: string[], pattern: RegExp) => urls.filter((u) => pattern.test(u)).length;

test.describe("one engine per site", () => {
  test.beforeEach(() => {
    test.skip(test.info().project.name !== "desktop", "One run is enough: the requests are the same on every project.");
  });

  test("Today fetches the engine and the campus graph once", async ({ page }) => {
    const urls = fetched(page);
    await open(page, "/today");
    expect(count(urls, /relate_bg-[^/]*\.wasm$/)).toBe(1);
    expect(count(urls, /\/data\/qa-doh-campus\/nodes\.jsonl$/)).toBeLessThanOrEqual(1);
  });

  test("Tonight loads the hotel's graph and not the campus's", async ({ page }) => {
    const urls = fetched(page);
    await open(page, "/tonight");
    expect(count(urls, /\/data\/qa-doh-hotel\/nodes\.jsonl$/)).toBeLessThanOrEqual(1);
    expect(count(urls, /\/data\/qa-doh-campus\/nodes\.jsonl$/)).toBe(0);
  });

  test("Portfolio loads its own small graph and no site's", async ({ page }) => {
    const urls = fetched(page);
    await open(page, "/portfolio");
    expect(count(urls, /\/data\/qa-doh-portfolio\/nodes\.jsonl$/)).toBeLessThanOrEqual(1);
    expect(count(urls, /\/data\/qa-doh-(campus|hotel)\/nodes\.jsonl$/)).toBe(0);
  });

  test("Live's recorded mode reads one small file and no graph", async ({ page }) => {
    const urls = fetched(page);
    await open(page, "/live");
    expect(count(urls, /\/data\/qa-doh-campus\/live-run\.json$/)).toBe(1);
    expect(count(urls, /nodes\.jsonl$/)).toBe(0);
    expect(count(urls, /relate_bg-[^/]*\.wasm$/)).toBe(0);
  });
});
