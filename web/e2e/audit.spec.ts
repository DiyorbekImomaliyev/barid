/**
 * Audit reads the ledger of the visitor's own copy: a decision made on the store is listed first, the chain is proved
 * in the browser, and an undo shows beside the approval it undoes.
 */
import AxeBuilder from "@axe-core/playwright";

import type { Page } from "@playwright/test";

import { expect, open, test } from "./fixtures";

/** Move to another screen inside the page, so the visitor's copy (and what was decided on it) stays. */
async function goTo(page: Page, route: string) {
  await page.evaluate((hash) => {
    window.location.hash = hash;
  }, route);
}

/** The Lecture Hall unit's card: four first-floor room groups cooled while empty and too cold, one cause. */
const CLASSROOMS = "C-zone_overcooled_unscheduled:LH-L1-Z1:20251217T0600";

test.describe("Audit on the store", () => {
  test("approve on the store → Audit lists it first → Verify passes → undo → both rows show", async ({ page }) => {
    // The store ships people's decisions and notes; this test counts what it adds to them.
    await open(page, "/audit");
    const rows = page.locator("li[data-event]");
    await expect(rows.first()).toBeVisible();
    const shipped = await rows.count();
    await goTo(page, "/today?list=all");
    await page.locator(`article[data-card="${CLASSROOMS}"]`).getByRole("link", { name: "Review" }).click();
    await page.getByRole("button", { name: /^Approve/ }).click();
    await expect(page.getByRole("status").filter({ hasText: "Approved" }).first()).toBeVisible();

    await goTo(page, "/audit");
    // The approval first, then what the store shipped.
    await expect(rows).toHaveCount(shipped + 1);
    await expect(rows.first()).toContainText("Approved");
    await expect(rows.first()).toContainText("Facility manager");
    await expect(rows.first().getByRole("link")).toHaveAttribute("href", new RegExp(`/findings/${encodeURIComponent(CLASSROOMS)}/review`));

    await rows.first().getByRole("button", { name: "Show record" }).click();
    await expect(rows.first().getByText("sha256:").first()).toBeVisible();

    await page.getByRole("button", { name: "Verify" }).click();
    const verdict = page.getByRole("status").filter({ hasText: "hold together" });
    await expect(verdict).toContainText("events hold together");
    await expect(verdict).toContainText("after the published head");
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    // Undo it on Today; both rows are in the log, the approval marked undone.
    await goTo(page, "/today");
    await page.getByRole("button", { name: "Undo" }).first().click();
    await goTo(page, "/audit");
    await expect(rows).toHaveCount(shipped + 2);
    await expect(rows.nth(0)).toContainText("Undid an approval of");
    await expect(rows.nth(1)).toContainText("Approved");
    await expect(rows.nth(1)).toContainText("Undone");
    await page.getByRole("button", { name: "Verify" }).click();
    await expect(page.getByRole("status").filter({ hasText: "hold together" })).toContainText("2 events after the published head");
  });

  test("the download is the ledger, one line per event, with the check's result", async ({ page }) => {
    await open(page, "/audit");
    // The untouched campus copy holds no decision; the one note it ships with is listed as a note.
    await expect(page.getByRole("heading", { name: "Decisions and notes 1" })).toBeVisible();
    await expect(page.locator("li[data-event]")).toContainText(["Added a note on"]);
    const saved = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download record" }).click();
    const file = await saved;
    expect(file.suggestedFilename()).toMatch(/^barid-ledger-QA-DOH-\d+\.jsonl$/);
    const path = await file.path();
    const lines = (await import("node:fs")).readFileSync(path, "utf8").trimEnd().split("\n");
    expect(JSON.parse(lines[0] ?? "")).toMatchObject({ barid_ledger: 1, verification: { ok: true } });
    expect(lines.length).toBeGreaterThan(40);
  });

  test("shows what the store holds of grades, and no sample", async ({ page }) => {
    await open(page, "/audit");
    await page.getByRole("button", { name: /How the agent.s judgments held up/ }).click();
    // The store holds an approved fix that M&V measured, so one judgment is graded, by its outcome's verdict.
    await expect(page.getByText(/^\d+ of \d+ judgments graded: \d+ verified, \d+ inconclusive, \d+ refuted\.$/)).toBeVisible();
  });

  test("the hotel's own ledger: approve on Tonight → Audit lists it → Verify passes", async ({ page }) => {
    await open(page, "/audit?site=hotel");
    // The hotel store ships people's decisions too; this test counts what it adds to them.
    const rows = page.locator("li[data-event]");
    await expect(rows.first()).toBeVisible();
    const shipped = await rows.count();
    // The hotel's record came with its data: its own chain, from its own genesis.
    await expect(page.getByText(/\d+ events? came with Barid/)).toBeVisible();

    await goTo(page, "/tonight?list=all");
    const card = page.locator("article[data-card]").first();
    const title = (await card.locator("h3").textContent()) ?? "";
    await card.getByRole("button", { name: "Approve" }).click();
    await expect(page.locator("[data-decided]").filter({ hasText: title })).toContainText("Approved");

    await goTo(page, "/audit");
    await expect(rows).toHaveCount(shipped + 1);
    await expect(rows.first()).toContainText("Approved");
    await expect(rows.first().getByRole("link")).toHaveAttribute("href", /site=hotel/);
    await page.getByRole("button", { name: "Verify" }).click();
    await expect(page.getByRole("status").filter({ hasText: "hold together" })).toContainText("events hold together");
    await expect(page.getByRole("main")).not.toContainText("Lecture Hall");

    const saved = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download record" }).click();
    expect((await saved).suggestedFilename()).toMatch(/^barid-ledger-QA-DOH-HOTEL-\d+\.jsonl$/);
  });
});

test.describe("The proof to take away", () => {
  for (const [site, query] of [
    ["qa-doh-campus", ""],
    ["qa-doh-hotel", "?site=hotel"],
  ] as const) {
    test(`${site}: the audit pack downloads with its size and store fingerprint, and its own README says how to check it`, async ({ page }) => {
      const manifest = (await (await page.request.get(`/data/${site}/manifest.json`)).json()) as { audit_pack: { file: string; store_fingerprint: string } };
      await open(page, `/audit${query}`);
      const link = page.getByRole("link", { name: /^Audit pack \([\d.]+ [kM]B\)$/ });
      await expect(link).toHaveAttribute("href", `data/${site}/${manifest.audit_pack.file}`);
      await expect(page.locator("[data-store-fingerprint]")).toHaveAttribute("data-store-fingerprint", manifest.audit_pack.store_fingerprint);
      await page.getByRole("button", { name: "How to check it" }).click();
      const lines = page.locator("[data-pack-readme]");
      await expect(lines).toContainText("shasum -a 256 -c SHA256SUMS");
      await expect(lines).toContainText(`barid audit verify --pack ${manifest.audit_pack.file}`);
    });
  }

  test("the events that came with the data open in place, newest first", async ({ page }) => {
    await open(page, "/audit");
    await page.getByRole("button", { name: /\d+ events? came with Barid/ }).click();
    const events = page.locator("[data-built-event]");
    const seqs = await events.evaluateAll((els) => els.map((e) => Number(e.getAttribute("data-built-event"))));
    expect(seqs.length).toBeGreaterThan(1);
    expect(seqs[0]).toBeGreaterThan(seqs.at(-1) ?? 0);
    await events.first().getByRole("button").click();
    await expect(events.first().locator("pre")).toContainText(/hash {2}sha256:[0-9a-f]{64}/);
  });
});
