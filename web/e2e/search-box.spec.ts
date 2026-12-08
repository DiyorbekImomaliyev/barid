/**
 * The top bar's search answers while you type: each keystroke runs the catalogue's hybrid search statement on the
 * visitor's copy of the site on screen, the hits are listed by kind, the keyboard moves through them, and the label under
 * the list opens the statement that ranked them.
 */
import { expect, open, READY_MS, test } from "./fixtures";

test.skip(({ isMobile }) => isMobile, "The top bar's search is a desktop control; the phone searches in Ask Barid.");

test("the campus search lists hits by kind as you type, in under 100 ms a keystroke", async ({ page }) => {
  await open(page, "/today");
  const box = page.getByRole("combobox", { name: "Search rooms, equipment, findings" });
  await box.fill("LH-AH");
  const label = page.locator("[data-box-search-ms]");
  // The first search waits for the copy, which opens after the first view is drawn, and for its search entries.
  await expect(label).toBeVisible({ timeout: READY_MS });
  const first = await label.getAttribute("data-box-search-ms");
  // The keystroke after a prefix is the one timed: the first search on a page also plans the statement.
  await box.press("U");
  await expect(label).not.toHaveAttribute("data-box-search-ms", first ?? "");
  expect(Number(await label.getAttribute("data-box-search-ms"))).toBeLessThan(100);
  const results = page.getByRole("listbox", { name: "Search results" });
  await expect(results.getByRole("group", { name: "Equipment" }).getByRole("option").first()).toContainText("Lecture Hall");

  await label.click();
  const statement = page.getByRole("dialog", { name: "Query: Search" });
  await statement.getByRole("tab", { name: "Cypher" }).click();
  await expect(statement.locator("pre")).toContainText("SEARCH e IN (FULLTEXT INDEX search_entry_text");
  await expect(statement.locator("pre")).toContainText("SEARCH e IN (VECTOR INDEX search_entry_embedding");
});

test("arrows choose a hit, Enter opens it, Escape closes then clears", async ({ page }) => {
  await open(page, "/today");
  const box = page.getByRole("combobox", { name: "Search rooms, equipment, findings" });
  await box.fill("too cold");
  const results = page.getByRole("listbox", { name: "Search results" });
  const options = results.getByRole("option");
  await expect(options.first()).toBeVisible({ timeout: READY_MS });
  // The groups follow Relate's ranking: the group of the best hit leads. Search ranks a name or tag that matches the
  // words first, so for "too cold" the rule named for it leads and the cards follow; Arrow down reaches the first card.
  const hits = await options.evaluateAll((els) => els.map((e) => e.getAttribute("data-hit") ?? ""));
  const card = hits.findIndex((h) => h.startsWith("C-"));
  expect(card).toBeGreaterThanOrEqual(0);
  await box.press("Escape");
  await expect(results).toHaveCount(0);
  for (let i = 0; i <= card; i++) await box.press("ArrowDown");
  await expect(options.nth(card)).toHaveAttribute("aria-selected", "true");
  const id = hits[card];
  await box.press("Enter");
  await expect(page).toHaveURL(new RegExp(`/findings/${encodeURIComponent(id ?? "").replace(/[()]/g, "\\$&")}/review`));

  // Words no entry holds give a plain "No match".
  await box.fill("zzzz");
  await expect(results).toContainText("No match for “zzzz”", { timeout: READY_MS });
  await box.fill("pump");
  await box.press("Escape");
  await box.press("Escape");
  await expect(box).toHaveValue("");
});

test("the hotel's search reads the hotel's own graph", async ({ page }) => {
  await open(page, "/tonight");
  const box = page.getByRole("combobox", { name: "Search rooms, equipment, findings" });
  await box.fill("humid");
  const results = page.getByRole("listbox", { name: "Search results" });
  // Search waits for the copy, which opens after the first view is drawn, and for its search entries.
  await expect(results.getByRole("option").first()).toBeVisible({ timeout: READY_MS });
  await expect(results.locator("[data-hit^='HTL-'], [data-hit*=':HTL-']").first()).toBeVisible();
  await expect(page.locator("[data-box-search-ms]")).toContainText("Full-text and vector, ranked in Relate");
});
