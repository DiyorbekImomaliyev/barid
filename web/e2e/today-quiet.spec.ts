/**
 * "Why this is quiet": a card memory has quietened opens the trail behind it, read on the visitor's copy with
 * `agent_memory_trail`: the note, who wrote it and when, the rule it applies to and the ledger event it came from, with
 * a way to Audit. The committed stores hold no notes yet, so the note is written here, as a visitor writes one.
 */
import { expect, open, test } from "./fixtures";

const CLASSROOMS = "C-zone_overcooled_unscheduled:ENG-L1-Z1:20251221T0700";

test("a quiet card opens the trail from its note to the ledger event it came from", async ({ page }) => {
  await open(page, "/today?list=all");
  await page.locator(`article[data-card="${CLASSROOMS}"]`).getByRole("button", { name: /^More actions/ }).click();
  await page.getByRole("menuitem", { name: "Dismiss…" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("radio", { name: /Expected use/ }).check();
  await dialog.getByRole("button", { name: "Dismiss finding" }).click();
  await dialog.getByRole("button", { name: "Add the note" }).click();
  await expect(dialog).toBeHidden();

  const quiet = page.getByRole("region", { name: "Kept quiet by a note" });
  await quiet.getByRole("button", { name: "Why this is quiet" }).click();
  const trail = page.getByRole("dialog", { name: "Why this is quiet" });
  const first = trail.locator('[data-trail-effect="suppresses"]');
  await expect(first).toContainText("Keeps it quiet");
  await expect(first).toContainText(/“Expected use: .+”/);
  await expect(first).toContainText(/Facility manager, \d{1,2} \w{3} \d{4} \d{2}:\d{2}/);
  await expect(first.locator("[data-trail-rules]")).toHaveAttribute("data-trail-rules", "zone_overcooled_unscheduled");
  expect(Number(await first.locator("[data-trail-source]").getAttribute("data-trail-source"))).toBeGreaterThan(0);
  await expect(first.locator("[data-trail-source]")).toContainText(/Ledger event \d+ sha256:/);

  await trail.getByRole("link", { name: "Open in Audit" }).click();
  await expect(page).toHaveURL(/#\/audit\?finding=/);
  // A row says what happened; why opens with its record.
  await expect(page.locator("li[data-event]").first()).toContainText(/Added a note on|Dismissed/);
});
