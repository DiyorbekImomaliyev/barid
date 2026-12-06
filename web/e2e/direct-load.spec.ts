/**
 * Every page of each site opened straight from its address, on a fresh profile: once it is ready, nothing of the
 * other site is on the screen. The words checked are each site's own: its name in the top bar, its demo note and its
 * place and equipment ids. A card's Review is opened by the id of the first open card in that site's bundle.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, open, test } from "./fixtures";

/** The first open card in a site's bundle, as written to disk. */
function firstCard(store: string): string {
  for (const line of readFileSync(join(process.cwd(), "public", "data", store, "nodes.jsonl"), "utf8").split("\n")) {
    if (!line.includes('"InboxItem"')) continue;
    const node = JSON.parse(line) as { id: string; props: { state?: string } };
    if (node.props.state === "new") return node.id;
  }
  throw new Error(`${store} has no open card`);
}

const CAMPUS_WORDS = ["QA-DOH Campus", "not a real campus", "Lecture Hall", "LH-"];
const HOTEL_WORDS = ["Hotel tower", "not a real hotel", "HTL-"];

const SITES = [
  {
    site: "campus",
    others: HOTEL_WORDS,
    pages: [
      "/today",
      "/today?list=all",
      "/explore",
      "/charts",
      "/savings",
      "/audit",
      "/settings",
      "/help",
      `/findings/${encodeURIComponent(firstCard("qa-doh-campus"))}/review`,
    ],
  },
  {
    site: "hotel",
    others: CAMPUS_WORDS,
    pages: [
      "/tonight",
      "/explore?site=hotel",
      "/charts?site=hotel",
      "/savings?site=hotel",
      "/audit?site=hotel",
      "/settings?site=hotel",
      "/help?site=hotel",
      `/findings/${encodeURIComponent(firstCard("qa-doh-hotel"))}/review?site=hotel`,
    ],
  },
] as const;

test.describe("each page opened directly shows only its own site", () => {
  for (const { site, others, pages } of SITES) {
    for (const route of pages) {
      test(`${site}: ${route}`, async ({ page }) => {
        await open(page, route);
        await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
        const text = await page.locator("body").innerText();
        for (const word of others) expect(text, `"${word}" on ${route}`).not.toContain(word);
      });
    }
  }
});
