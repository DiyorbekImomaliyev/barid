/**
 * "Why this is quiet": a card memory has quietened opens the trail behind it, read on the visitor's copy with
 * `agent_memory_trail`: the note, who wrote it and when, the rule it applies to and the ledger event it came from, with
 * a way to Audit, on the note the campus store ships.
 */
import { expect, open, test } from "./fixtures";

test("a quiet card opens the trail from its note to the ledger event it came from", async ({ page }) => {
  // The campus store ships one card kept quiet: an energy manager's expectation on the Library cooling station.
  await open(page, "/today?list=all");
  const quiet = page.getByRole("region", { name: "Kept quiet by a note" });
  await quiet.getByRole("button", { name: "Why this is quiet" }).click();
  const trail = page.getByRole("dialog", { name: "Why this is quiet" });
  const first = trail.locator('[data-trail-effect="suppresses"]');
  await expect(first).toContainText("Keeps it quiet");
  await expect(first).toContainText(/“The Library heat exchanger is fouled.+”/);
  await expect(first).toContainText(/Energy manager, \d{1,2} \w{3} \d{4} \d{2}:\d{2}/);
  await expect(first.locator("[data-trail-rules]")).toHaveAttribute("data-trail-rules", "ets_low_delta_t");
  expect(Number(await first.locator("[data-trail-source]").getAttribute("data-trail-source"))).toBeGreaterThan(0);
  await expect(first.locator("[data-trail-source]")).toContainText(/Ledger event \d+ sha256:/);

  await trail.getByRole("link", { name: "Open in Audit" }).click();
  await expect(page).toHaveURL(/#\/audit\?finding=/);
  // A row says what happened; why opens with its record.
  await expect(page.locator("li[data-event]").filter({ hasText: /^Added a note on/ }).first()).toBeVisible();
});
