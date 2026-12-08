/**
 * "How the graph helped" on Review: every figure on the line is read from the queries behind the card, run again on the
 * visitor's copy under PROFILE, and each opens the query it comes from. The totals are the sums of the runs listed.
 */
import { expect, open, READY_MS, test } from "./fixtures";

const CARDS = [
  ["campus", "C-zone_too_cold:ENG-L1-Z2:20260906T1600", ""],
  ["hotel", "C-guest_room_humidity_high:HTL-Z906:20260925T0200", "?site=hotel"],
] as const;

for (const [site, card, query] of CARDS) {
  test(`the ${site}'s Review says what the graph did, each figure from its run`, async ({ page }) => {
    await open(page, `/findings/${encodeURIComponent(card)}/review${query}`);
    const line = page.getByLabel("How the graph helped");
    // The line's runs come after the screen is ready, and on the hotel they wait in the copy's queue behind its search entries, which
    // load once the first screen is drawn: they get the time a page gets to load.
    await expect(line).toBeVisible({ timeout: READY_MS });

    const walks = Number(await line.locator("[data-graph-walks]").getAttribute("data-graph-walks"));
    expect(walks).toBeGreaterThan(0);
    await line.locator("[data-graph-walks]").click();
    const path = page.getByRole("dialog", { name: "Query: The path" });
    await expect(path).toContainText("The evidence path");
    await expect(path.locator("[data-db-hits]")).toHaveText(/^[\d,]+ db hits?$/);
    await page.keyboard.press("Escape");

    const queries = line.locator("[data-graph-queries]");
    const count = Number(await queries.getAttribute("data-graph-queries"));
    await queries.click();
    const runs = page.getByRole("dialog", { name: "The queries behind this card" });
    await expect(runs.locator("[data-run]")).toHaveCount(count);
    const hits = (await runs.locator("td[data-db-hits]").evaluateAll((cells) => cells.map((c) => Number(c.getAttribute("data-db-hits"))))).reduce((s, n) => s + n, 0);
    expect(hits).toBeGreaterThan(0);
    // The line says how many queries; their db hits and time are totalled in the list, not on the plain line.
    await expect(runs.locator("[data-graph-totals]")).toContainText(`${hits.toLocaleString("en-GB")} db hit`);
    await expect(runs.locator("[data-run]").first()).toHaveAttribute("data-run", "web_today_path");
  });
}
