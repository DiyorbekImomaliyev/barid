/**
 * Tonight reads the hotel's own graph on the visitor's copy: the rooms at the hour shown, the cards in the store's
 * rank, the decisions on the copy, and the humidity limit. Every count here is worked out from the bundle on disk
 * (`hotel-store.ts`), apart from the page, and must be the one the page shows.
 */
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { disk, type State } from "./hotel-store";
import { expect, open, test, READY_MS } from "./fixtures";

const STATES: State[] = ["rented", "out", "arrival", "unrented", "ooo"];

async function legend(page: Page): Promise<Record<string, number>> {
  const counts = await page.locator("[data-legend]").evaluateAll((els) => els.map((e) => [e.getAttribute("data-legend") ?? "", Number(e.getAttribute("data-count"))] as const));
  return Object.fromEntries(counts);
}

const needsCards = (page: Page) => page.locator("article[data-card]");

test.describe("Tonight on the hotel's graph", () => {
  test("lists the open cards in the store's rank, with no sample data, and the hotel's own last hour", async ({ page }) => {
    await open(page, "/tonight");
    const expected = disk().cards.filter((c) => c.state === "new" && c.open);
    expect(expected.length).toBeGreaterThan(0);
    await expect(needsCards(page)).toHaveCount(expected.length);
    expect(await needsCards(page).locator("h3").allTextContents()).toEqual(expected.map((c) => c.title));
    await expect(page.getByRole("radio", { name: /^Needs you/ })).toContainText(String(expected.length));
    await expect(page.locator("[data-clock]")).toHaveText("Data to 31 Oct 2026, 23:00");
    // The list stays short: what approving does is on Review, not on each card.
    await expect(page.getByText(/^Approving opens a work order/)).toHaveCount(0);
    await expect(needsCards(page).first().getByRole("list", { name: "What approving does" })).toHaveCount(0);
    await expect(page.locator("[data-copy]").first()).toContainText("Your copy");
  });

  test("each card says where, when, its figure, its safety mark and the store's action", async ({ page }) => {
    await open(page, "/tonight");
    const first = needsCards(page).first();
    // Many rooms are counted, not listed: "Show rooms in the tower" lights them.
    await expect(first.locator("[data-where]")).toHaveText(/^\d+ rooms(, \d+ open now)?$/);
    await expect(first.getByText(/^Running since /)).toBeVisible();
    await expect(first.getByText("No saving estimated")).toBeVisible();
    await expect(first.getByText("Safety floor")).toBeVisible();
    await expect(first.locator("[data-action]")).not.toBeEmpty();
    // The place line names the floors the rooms share; "What they share" is kept for what else they share.
    await expect(first.getByText("Levels 8–9", { exact: true })).toBeVisible();
    await expect(first.locator("[data-shared]")).toHaveCount(0);
  });

  test("picking a card narrows the tower's bands to that card's floors", async ({ page }) => {
    await open(page, "/tonight");
    const tower = page.getByRole("region", { name: "Tower" });
    const floors = async () => ((await tower.getAttribute("data-bands")) ?? "").split(" ").filter(Boolean);
    // Before a pick: every floor where an undecided, running card has a room.
    await expect(tower).toHaveAttribute("data-bands", /^\d+( \d+){2,}$/);
    const all = await floors();
    const card = needsCards(page).filter({ has: page.getByText("Levels 8–9", { exact: true }) }).first();
    await card.getByRole("button", { name: "Show rooms in the tower" }).click();
    await expect(tower).toHaveAttribute("data-bands", "8 9");
    await card.getByRole("button", { name: "Hide rooms in the tower" }).click();
    await expect(tower).toHaveAttribute("data-bands", all.join(" "));
  });

  test("the room states at the hour shown are the store's, counted from queries", async ({ page }) => {
    await open(page, "/tonight");
    const d = disk();
    const shown = await legend(page);
    for (const s of STATES) expect(shown[s], s).toBe(d.counts(20)[s]);
    expect(Object.values(shown).slice(0, 5).reduce((a, b) => a + b, 0)).toBe(d.rooms.length);
    const rented = d.counts(20).rented + d.counts(20).out;
    await expect(page.getByRole("status", { name: "Hotel status" })).toContainText(`${String(rented)}/${String(d.rooms.length)}`);
    await expect(page.getByRole("status", { name: "Hotel status" })).toContainText(`${String(Math.round((rented / d.rooms.length) * 1000) / 10)} %`);
    // Every room in the tower carries its state.
    const cells = await page.locator("button[data-room]").evaluateAll((els) => els.map((e) => [e.getAttribute("data-room") ?? "", e.getAttribute("data-state") ?? ""] as const));
    expect(cells).toHaveLength(d.rooms.length);
    for (const [id, state] of cells) expect(state, id).toBe(d.statesAt(20).get(id));
    // Another hour, another state: the morning has rooms arriving today.
    await page.getByRole("slider", { name: "Hour shown" }).fill("9");
    await expect(page.locator("[data-hour]")).toContainText("09:00");
    const morning = await legend(page);
    for (const s of STATES) expect(morning[s], `${s} at 09:00`).toBe(d.counts(9)[s]);
    expect(morning.arrival).toBeGreaterThan(0);
  });

  test("a room shows its state, temperature, humidity and stay at the hour shown", async ({ page }) => {
    await open(page, "/tonight");
    const d = disk();
    const room = d.rooms.find((r) => d.statesAt(20).get(r.id) === "rented");
    expect(room).toBeDefined();
    if (!room) return;
    await page.locator(`button[data-room="${room.id}"]`).click();
    const panel = page.locator('[data-panel="room"]');
    const reading = d.readingAt(room.zone, 20);
    await expect(panel).toContainText(`Room ${room.number}`);
    await expect(panel.locator("[data-room-state]")).toHaveText("Rented");
    await expect(panel.locator("[data-temp]")).toHaveAttribute("data-temp", String(reading.temp));
    await expect(panel.locator("[data-rh]")).toHaveAttribute("data-rh", String(reading.rh));
    // The stay is read on the copy, which opens after the first view is drawn: until then it says it is reading.
    await expect(page.locator("#root")).toHaveAttribute("data-copy", "confirmed", { timeout: READY_MS });
    await expect(panel).toContainText(/Stay \d+ \w+ to \d+ \w+, \d+ nights?/);
    // A floor reads its rooms' states too.
    await page.getByRole("button", { name: /^Floor 12$/ }).click();
    await expect(page.locator('[data-panel="floor"]')).toContainText("Floor 12");
  });

  test("selecting a card lights its rooms from the findings, and only those", async ({ page }) => {
    await open(page, "/tonight");
    const card = disk().cards.find((c) => c.state === "new" && c.open);
    expect(card).toBeDefined();
    const first = needsCards(page).first();
    await first.getByRole("button", { name: "Show rooms in the tower" }).click();
    const roomIds = disk().rooms.filter((r) => card?.zones.includes(r.zone)).map((r) => r.id);
    const lit = await page.locator("button[data-lit]").evaluateAll((els) => els.map((e) => e.getAttribute("data-room")).sort());
    expect(lit).toEqual([...roomIds].sort());
    await first.getByRole("button", { name: "Hide rooms in the tower" }).click();
    await expect(page.locator("button[data-lit]")).toHaveCount(0);
  });

  test("approve, undo and dismiss change the visitor's copy", async ({ page, isMobile }) => {
    await open(page, "/tonight?list=all");
    const total = await needsCards(page).count();
    const needs = disk().cards.filter((c) => c.state === "new" && c.open).length;
    const first = needsCards(page).first();
    const title = (await first.locator("h3").textContent()) ?? "";
    // The graph change is shown on Review (review-graph.spec); the list stays short.
    await first.getByRole("button", { name: "Approve" }).click();
    const row = page.locator("[data-decided]").filter({ hasText: title });
    await expect(row).toContainText("Approved · work order WO-");
    await expect(needsCards(page)).toHaveCount(total - 1);
    await expect(page.getByRole("radio", { name: /^Needs you/ })).toContainText(String(needs - 1));
    // The rail's badge counts what still needs the person.
    if (!isMobile) await expect(page.getByRole("link", { name: new RegExp(`Tonight, ${String(needs - 1)} need you`) })).toBeVisible();
    // Undo withdraws the approval and keeps it on record: the card is back to be decided, as it is on Today.
    await row.getByRole("button", { name: "Undo" }).click();
    await expect(needsCards(page)).toHaveCount(total);
    await expect(needsCards(page).filter({ hasText: title }).getByRole("region", { name: "Approval withdrawn" })).toBeVisible();
    await expect(page.getByRole("radio", { name: /^Needs you/ })).toContainText(String(needs));
    // A dismissal is final and leaves the list.
    await needsCards(page).first().getByRole("button", { name: /^More actions/ }).click();
    await page.getByRole("menuitem", { name: /^Dismiss/ }).click();
    await page.getByRole("dialog").getByRole("radio", { name: /Not now/ }).click();
    await page.getByRole("dialog").getByRole("button", { name: /^Dismiss/ }).click();
    await expect(page.getByRole("radio", { name: /^Needs you/ })).toContainText(String(needs - 1));
  });

  test("a card opens in Review on the hotel's copy: its path, Show why, its figure and Approve", async ({ page }) => {
    // A card on a unit, not on guest rooms: a unit card carries the agent's judgment once one is recorded.
    const unit = disk().cards.find((c) => c.state === "new" && c.zones.length === 0);
    expect(unit, "an undecided card on a unit").toBeDefined();
    const id = unit?.id ?? "";
    await open(page, "/tonight?list=all");
    await page.locator(`article[data-card="${id}"]`).getByRole("link", { name: "Review" }).click();
    await expect(page).toHaveURL(/site=hotel/);
    await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(unit?.title ?? "");
    await expect(page.getByRole("link", { name: "Tonight", exact: true }).first()).toBeVisible();
    await expect(page.getByRole("list", { name: /^Why/ }).getByRole("listitem").first()).toContainText("Cooling plant");
    await page.getByRole("button", { name: "Show why" }).click();
    const why = page.getByRole("region", { name: "The query behind the path" });
    await expect(why).toContainText("MATCH (c:InboxItem {id: $card})");
    await expect(why.getByRole("row")).not.toHaveCount(0);
    await page.getByRole("button", { name: "Show the graph change" }).click();
    await expect(page.getByLabel("The graph change approving makes")).toContainText("+ Decision");
    await page.getByRole("button", { name: /^Approve/ }).click();
    await expect(page.getByRole("status").filter({ hasText: "Approved" }).first()).toBeVisible();
    await expect(page.getByRole("main")).not.toContainText("Lecture Hall");
    // Back on Tonight, the approval is on the hotel's copy.
    await page.getByRole("link", { name: "Tonight", exact: true }).first().click();
    await expect(page.locator("[data-decided]").filter({ hasText: unit?.title ?? "" })).toContainText("Approved · work order WO-");
  });

  test("the humidity limit is the rule's, can be tried, and marks rooms apart from the findings", async ({ page }) => {
    await open(page, "/tonight");
    const d = disk();
    const input = page.getByRole("spinbutton", { name: "Humidity limit, %" });
    await expect(input).toHaveValue(String(d.humidityLimit));
    const status = page.locator("[data-over-count]");
    const stored = d.above(20, d.humidityLimit).length;
    await expect(status).toContainText(`${String(stored)} ${stored === 1 ? "room" : "rooms"} above ${String(d.humidityLimit)} % at`);
    const needs = d.cards.filter((c) => c.state === "new" && c.open).length;
    await input.fill("60");
    const over = d.above(20, 60);
    expect(over.length).toBeGreaterThan(d.above(20, d.humidityLimit).length);
    await expect(status).toHaveAttribute("data-over-count", String(over.length));
    const marked = await page.locator("button[data-over]").evaluateAll((els) => els.map((e) => e.getAttribute("data-room")).sort());
    expect(marked).toEqual([...over].sort());
    // The findings do not move.
    await expect(needsCards(page)).toHaveCount(needs);
    // The visitor's limit is kept for the next visit, and the rule's own can be put back.
    await page.reload();
    await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
    await expect(page.getByRole("spinbutton", { name: "Humidity limit, %" })).toHaveValue("60");
    await page.getByRole("button", { name: /^Use the rule/ }).click();
    await expect(page.getByRole("spinbutton", { name: "Humidity limit, %" })).toHaveValue(String(d.humidityLimit));
  });

  test("works when the browser keeps nothing", async ({ page }) => {
    await page.addInitScript(() => {
      Object.defineProperty(window, "localStorage", {
        get() {
          throw new DOMException("denied", "SecurityError");
        },
      });
    });
    await open(page, "/tonight");
    await page.getByRole("spinbutton", { name: "Humidity limit, %" }).fill("58");
    await expect(page.locator("[data-over-count]")).toHaveAttribute("data-over-count", String(disk().above(20, 58).length));
  });

  test("the two room rules are explained once, in the standard's words, with the store's numbers", async ({ page }) => {
    await open(page, "/tonight");
    const d = disk();
    await expect(page.locator("[data-rules]")).toBeHidden();
    await page.getByRole("button", { name: "The two room rules" }).click();
    const rules = page.locator("[data-rules]");
    await expect(rules).toContainText("ASHRAE 90.1-2019 guest-room rule (addendum bk)");
    await expect(rules).toContainText("not local law");
    await expect(rules).toContainText(`${String(Math.round(d.riseK * 1.8))} °F (about ${String(Math.round(d.riseK * 10) / 10)} K) within ${String(d.setbackMinutes)} minutes`);
    await expect(rules).toContainText(`${String(Math.round(d.unrentedC * 1.8 + 32))} °F`);
    await expect(rules).toContainText(`${String(d.humidityLimit)} %`);
  });

  test("a card a recorded answer explains links to that answer, read once the screen is ready", async ({ page }) => {
    // The hotel has no recording yet: one is served in place of its sessions.json, about the top card's own finding.
    let named: (card: string) => void = () => undefined;
    const top = new Promise<string>((resolve) => {
      named = resolve;
    });
    let asked = false;
    await page.route("**/data/qa-doh-hotel/sessions.json", async (route) => {
      asked = true;
      // The finding the card is raised for, as the bundle's graph links it.
      const card = await top;
      const raised = readFileSync(join(process.cwd(), "public", "data", "qa-doh-hotel", "rels.jsonl"), "utf8")
        .split("\n")
        .filter(Boolean)
        .map((l) => JSON.parse(l) as { s: string; t: string; type: string })
        .find((r) => r.s === card && r.type === "RAISED_FOR");
      const fault = raised?.t ?? "";
      const record = {
        format: 2,
        id: "t-night",
        question: "What needs the night manager first tonight?",
        model: "claude-sonnet-4-6",
        store: "stores/qa-doh-hotel.rl",
        as_of: "2026-10-31",
        created_at: "2026-12-07T10:00:00+03:00",
        explore: false,
        report: { summary: "The top card first: its rooms are above the humidity limit tonight. Then the rest." },
        diagnosis: { summary: "The top card first.", building: null, findings: [{ claim: "Its rooms are above the limit.", fault_ids: [fault], entity_ids: [], evidence: [] }], open_questions: [] },
        tool_calls: [],
        usage: { cost_usd: 0.01, duration_ms: 9000, input_tokens: 100, output_tokens: 20, num_turns: 1 },
      };
      await route.fulfill({ json: { format: "barid-sessions/1", sessions: [{ judgments: [], record }] } });
    });
    await open(page, "/tonight");
    const first = needsCards(page).first();
    named((await first.getAttribute("data-card")) ?? "");
    const link = first.locator("[data-explained]");
    await expect(link).toHaveText("Ask Barid explained this");
    expect(asked).toBe(true);
    // Only the card the answer is about links to it.
    await expect(page.locator("[data-explained]")).toHaveCount(1);
    await link.click();
    const dock = page.locator('aside[aria-label="Ask Barid"]');
    await expect(dock.locator('[data-answer="t-night"]')).toBeVisible();
    await expect(dock.locator("[data-lead]")).toHaveText("The top card first: its rooms are above the humidity limit tonight.");
  });

  test("has no axe violations in either theme", async ({ page }) => {
    for (const theme of ["dark", "light"] as const) {
      await open(page, "/tonight", { theme });
      await page.getByRole("button", { name: "The two room rules" }).click();
      const results = await new AxeBuilder({ page }).analyze();
      expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(" | ")}`), theme).toEqual([]);
    }
  });
});
