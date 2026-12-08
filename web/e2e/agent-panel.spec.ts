import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { collect, disagreements } from "./facts";
import { expect, open, test } from "./fixtures";

/**
 * Ask Barid from the top bar: the recorded answers replay with their work shown, and on both sites the graph is searched
 * and read around a node on the visitor's copy, with no model called.
 */

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

async function axe(page: Page) {
  const results = await new AxeBuilder({ page }).include('aside[aria-label="Ask Barid"]').withTags(TAGS).analyze();
  return results.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.id} (${v.impact ?? ""}): ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`);
}

const dockOf = (page: Page) => page.locator('aside[aria-label="Ask Barid"]');

const campusFile = (name: string) => readFileSync(join(process.cwd(), "public", "data", "qa-doh-campus", name), "utf8");

/** The campus graph's nodes, as the bundle carries them. */
const campusNodes = () =>
  campusFile("nodes.jsonl")
    .split("\n")
    .filter(Boolean)
    .map((l) => JSON.parse(l) as { id: string; props: Record<string, unknown> });

/** Plant electricity per kWh of cooling: the manifest's kW per ton over the 3.51685 kWh of cooling in a ton-hour. */
function plantFactor(): number {
  const sentence = (JSON.parse(campusFile("manifest.json")) as { impact_assumptions: string }).impact_assumptions;
  return Number(/plant electricity at ([\d.]+) kW\/TR/.exec(sentence)?.[1]) / 3.51685;
}

interface RecordedCall {
  tool: string;
  query_id?: string | null;
  digest: string | null;
  error?: unknown;
}
interface Recorded {
  id: string;
  model: string;
  usage?: { cost_usd?: number };
  tool_calls: RecordedCall[];
}

/** The answers a site's bundle ships, as recorded: the panel's figures are read from these, never typed here. */
const recorded = (site: string) =>
  (JSON.parse(readFileSync(join(process.cwd(), "public", "data", site, "sessions.json"), "utf8")) as { sessions: { record: Recorded }[] }).sessions.map(
    (s) => s.record,
  );
const answer = (site: string, id: string): Recorded => {
  const found = recorded(site).find((r) => r.id === id);
  if (!found) throw new Error(`${site} ships no answer ${id}`);
  return found;
};
/** "claude-sonnet-5-5" as the panel names it: "Claude Sonnet 5.5". */
const modelWords = (id: string) =>
  id
    .replace(/^claude-([a-z]+)-(\d+)-(\d+)$/, (_, family: string, major: string, minor: string) => `Claude ${family.charAt(0).toUpperCase()}${family.slice(1)} ${major}.${minor}`);
/** Money as the panel's usage line writes it. */
const usd = (n: number) => `$${n < 0.1 ? n.toFixed(3) : n.toFixed(2)}`;
/** The first step (from 1) that ran a catalogue query in the store, and the first estimate that returned. */
const firstCheck = (r: Recorded) => r.tool_calls.findIndex((c) => c.tool.endsWith("read_cypher") && c.query_id && c.digest && !c.error) + 1;
const firstEstimate = (r: Recorded) => r.tool_calls.findIndex((c) => c.tool.endsWith("estimate_saving") && c.digest && !c.error) + 1;

async function openAsk(page: Page, route: string) {
  await open(page, route);
  // The top bar's button; a card's "Ask Barid explained this" is another.
  await page.getByRole("button", { name: "Ask Barid", exact: true }).click();
  const dock = dockOf(page);
  await expect(dock.getByRole("heading", { name: "Ask Barid", exact: true })).toBeVisible();
  return dock;
}

test.describe("Ask Barid on the campus", () => {
  test("a recorded answer replays with its card, its evidence and its work, and a step runs again on the copy", async ({ page }) => {
    const dock = await openAsk(page, "/today");
    await expect(dock.locator("[data-question]")).toHaveCount(recorded("qa-doh-campus").length);
    expect(await axe(page)).toEqual([]);

    const flagship = answer("qa-doh-campus", "flagship");
    await dock.locator('[data-question="flagship"]').click();
    await expect(dock.locator("[data-lead]")).toContainText("Lecture Hall");
    const header = dock.locator("[data-recorded]");
    await expect(header).toContainText("recorded answer");
    await expect(header).toContainText(modelWords(flagship.model));
    await expect(header).toContainText("qa-doh-campus-2025.rl");
    await expect(header).toContainText("data to 31 Dec 2025");
    const card = dock.locator("article[data-card]").first();
    await expect(card).toBeVisible({ timeout: 15_000 });
    await expect(card.getByRole("link", { name: "Review" })).toHaveAttribute("href", /\/findings\/.+\/review/);
    await expect(dock.locator("[data-usage]")).toContainText(`AI cost ${usd(flagship.usage?.cost_usd ?? 0)}`);

    const n = flagship.tool_calls.length;
    await dock.getByRole("button", { name: /^Evidence · \d+ checks$/ }).click();
    await dock.getByRole("button", { name: new RegExp(`^Show your work · ${String(n)} steps`) }).click();
    const steps = dock.locator("li[data-step]");
    await expect(steps).toHaveCount(n);
    await expect(dock.locator('li[data-decision="deny"]')).toHaveCount(0);

    const check = String(firstCheck(flagship));
    const step = dock.locator(`li[data-step="${check}"]`);
    await dock.locator(`li[data-step="${check}"] > button`).click();
    await expect(step).toContainText("Allowed");
    await step.getByRole("button", { name: "Run on your copy" }).click();
    const comparison = step.locator("[data-comparison]");
    await expect(comparison).toBeVisible({ timeout: 15_000 });
    // The copy holds data to 31 Oct 2026 and the recording read the 2025 store: the panel says so instead of failing.
    await expect(comparison).toHaveAttribute("data-comparison", /^(same|later)$/);
    if ((await comparison.getAttribute("data-comparison")) === "later") await expect(comparison).toContainText("Your copy holds data to 31 Oct 2026");
    await step.getByRole("button", { name: "Cypher" }).click();
    await expect(step.locator("pre").first()).toContainText("MATCH");

    // A fault-cost estimate reads as a rough one, and names the model card that says how rough.
    const estimate = dock.locator(`li[data-step="${String(firstEstimate(flagship))}"]`);
    await expect(estimate.locator("> button")).toContainText("Rough estimate of a fault's cost");
    await estimate.locator("> button").click();
    const modelCard = (await estimate.locator("[data-estimate-card] .type-mono-12").textContent()) ?? "";
    expect(existsSync(join(process.cwd(), "..", modelCard)), modelCard).toBe(true);

    // The panel's own copy keeps to the product's words; the recorded words are quotes.
    expect(disagreements([await collect(page, "Ask Barid, flagship")])).toEqual([]);
    expect(await axe(page)).toEqual([]);
  });

  test("search finds a unit in under 100 ms and opens what it affects and days like this", async ({ page }) => {
    const dock = await openAsk(page, "/today");
    // A person types: the first keystrokes also plan the statement, and the claim is per keystroke after that.
    await dock.locator("[data-ask-search]").fill("LH-AHU");
    const line = dock.locator("[data-search-ms]");
    await expect(line).toBeVisible({ timeout: 15_000 });
    const first = await line.getAttribute("data-search-ms");
    await dock.locator("[data-ask-search]").fill("LH-AHU-1");
    await expect(line).not.toHaveAttribute("data-search-ms", first ?? "");
    const hit = dock.locator('[data-hit="LH-AHU-1"]');
    await expect(hit).toBeVisible({ timeout: 15_000 });
    // Relate searched the copy: the line says how, and the chip holds the one statement that did it.
    await expect(line).toContainText("Full-text + vector, fused in Relate");
    // Per keystroke, the best of five: the suite's parallel workers share the processor, so one slow keystroke is theirs.
    const times = [Number(await line.getAttribute("data-search-ms"))];
    for (const unit of ["LH-AHU-2", "LH-AHU-1", "LH-AHU-2", "LH-AHU-1"]) {
      await dock.locator("[data-ask-search]").fill(unit);
      await expect(dock.locator(`[data-hit="${unit}"]`)).toBeVisible({ timeout: 15_000 });
      times.push(Number(await line.getAttribute("data-search-ms")));
    }
    // Under 100 ms on an ordinary laptop; GitHub's shared two-core runners take about twice as long.
    expect(Math.min(...times)).toBeLessThan(process.env.CI ? 250 : 100);
    const trigger = dock.getByRole("button", { name: /^Query behind search/ });
    await trigger.click();
    const chip = page.getByRole("dialog", { name: "Query: Search" });
    await chip.getByRole("tab", { name: "Cypher" }).click();
    await expect(chip.locator("pre")).toContainText("SEARCH e IN (FULLTEXT INDEX search_entry_text");
    await expect(chip.locator("pre")).toContainText("SEARCH e IN (VECTOR INDEX search_entry_embedding");
    // Escape would close the panel too; the chip toggles.
    await trigger.click();
    await expect(chip).toBeHidden();
    expect(await axe(page)).toEqual([]);

    await hit.click();
    const affected = dock.locator('section[data-section="affected"]');
    await expect(affected.locator("[data-ring]").first()).toBeVisible({ timeout: 15_000 });
    await expect(affected).toContainText("Serves it");
    await expect(affected).toContainText("Feeds");
    await expect(affected.getByRole("link", { name: "Open in Connections" })).toHaveAttribute("href", /view=connections&node=LH-AHU-1/);

    const days = dock.locator('section[data-section="days"] a[data-day]');
    await expect(days).toHaveCount(7, { timeout: 15_000 });
    await expect(days.first()).toContainText("This day");
    for (const href of await days.evaluateAll((as) => as.map((a) => a.getAttribute("href") ?? ""))) {
      expect(href).toMatch(/\/charts\?building=QA-DOH-LH&day=\d{4}-\d{2}-\d{2}$/);
    }
    // A day's figure is its electricity for cooling, as Charts shows it: the meter's cooling at the manifest's factor.
    await expect(dock.locator('section[data-section="days"]')).toContainText("Electricity");
    const dayId = (await days.nth(1).getAttribute("data-day")) ?? "";
    const cooling = campusNodes().find((n) => n.id === dayId)?.props.kwh;
    if (typeof cooling !== "number") throw new Error(`the bundle has no day profile ${dayId}`);
    await expect(days.nth(1).locator("[data-day-kwh]")).toHaveText(`${new Intl.NumberFormat("en-GB").format(Math.round(cooling * plantFactor()))} kWh`);
    expect(await axe(page)).toEqual([]);

    await dock.getByRole("button", { name: "Back" }).click();
    await expect(hit).toBeVisible();
  });

  test("Enter in the top bar's search opens the results in the panel", async ({ page, isMobile }) => {
    test.skip(isMobile, "The top bar's search is a desktop control.");
    await open(page, "/savings");
    await page.locator("#global-search").fill("library second floor");
    await page.locator("#global-search").press("Enter");
    const dock = dockOf(page);
    await expect(dock.locator("[data-ask-search]")).toHaveValue("library second floor");
    await expect(dock.locator("[data-hit]").first()).toBeVisible({ timeout: 15_000 });
  });

  test("on Review, the panel opens on the card in view", async ({ page }) => {
    await open(page, "/today");
    await page.locator('a[href*="/review"]').first().click();
    await expect(page).toHaveURL(/\/review/);
    await expect(page.locator("#root")).toHaveAttribute("data-ready", "true");
    await page.getByRole("button", { name: "Ask Barid" }).click();
    const dock = dockOf(page);
    const subject = dock.locator("article[data-subject]");
    await expect(subject).toBeVisible({ timeout: 15_000 });
    await expect(subject.locator("article[data-card]")).toBeVisible();
    await expect(subject.locator('section[data-section="affected"] [data-ring]').first()).toBeVisible({ timeout: 15_000 });
    await expect(dock.locator("[data-question]")).toHaveCount(recorded("qa-doh-campus").length);
  });

  test("Explore's Ask Barid tab is the same panel", async ({ page }) => {
    await open(page, "/explore?tab=agent");
    await expect(page.locator("[data-question]")).toHaveCount(recorded("qa-doh-campus").length, { timeout: 15_000 });
    await expect(dockOf(page)).toHaveCount(0);
  });
});

test.describe("Each recorded answer at its best", () => {
  test("the opening line stands alone, the model is named, and a long question wraps inside the panel", async ({ page }) => {
    const dock = await openAsk(page, "/today");
    // The line is a sentence that says something on its own, never a bare "Yes." or "No.".
    await dock.locator('[data-question="s4"]').click();
    await expect(dock.locator("[data-lead]")).toHaveText(/^(?!(Yes|No)\.$).{40,}[.!?]$/);
    await expect(dock.locator("[data-recorded]")).toContainText(modelWords(answer("qa-doh-campus", "s4").model));
    const asked = dock.locator("[data-asked]");
    await expect(asked).toBeVisible();
    const body = dock.locator("[data-ask-body]");
    expect(await body.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
    const [box, panel] = [await asked.boundingBox(), await body.boundingBox()];
    expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual((panel?.x ?? 0) + (panel?.width ?? 0));
  });

  test("a session in the newer format: each step's time and cost, the Explore repair, and a recorded search run again with its digest", async ({ page }) => {
    // A session of the format the recordings write (format 2, times and costs per call, Explore on), served in place
    // of the hotel's sessions.json. Its search step is the parity fixture's: the rows Python's search returned on the
    // hotel store, so the digest it records is the one the agent's tool writes for them.
    const parity = JSON.parse(readFileSync(join(process.cwd(), "..", "tests", "agent", "fixtures", "search_parity.json"), "utf8")) as {
      sites: Record<string, { queries: { text: string; rows: Record<string, unknown>[] }[] }>;
    };
    const searched = parity.sites["qa-doh-hotel"]?.queries.find((q) => q.text === "pool dehumidification unit");
    if (!searched) throw new Error("the parity fixture has no hotel pool search");
    const sorted = (v: unknown): unknown =>
      Array.isArray(v) ? v.map(sorted) : v !== null && typeof v === "object" ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => (a < b ? -1 : 1)).map(([k, x]) => [k, sorted(x)])) : v;
    // Python prints a whole float as "1.0"; the fixture's scores have none, so sorted JSON is Python's canonical text.
    expect(searched.rows.flatMap((r) => [r.rrf, r.words_score, r.vector_score]).filter((x) => typeof x === "number" && Number.isInteger(x))).toEqual([]);
    const digest = `sha256:${createHash("sha256").update(JSON.stringify(sorted({ hits: searched.rows, text: searched.text }))).digest("hex")}`;
    const refusal = "Explore refused the statement. It names a label the store does not have (Relate 01N50). You may repair it once: send one corrected statement.";
    const question =
      "The pool hall has felt clammy in the evenings since the cover went on at night, and the night manager wants to know whether the dehumidification unit is keeping up or whether something else changed?";
    const record = {
      format: 2,
      id: "t-pool",
      question,
      model: "claude-sonnet-4-6",
      store: "stores/qa-doh-hotel.rl",
      as_of: "2026-10-31",
      created_at: "2026-12-07T10:00:00+03:00",
      explore: true,
      report: { summary: "Yes. The pool hall unit keeps up: it holds its set point every evening. The cover cut its load." },
      diagnosis: { summary: "Yes.", building: null, findings: [], open_questions: [] },
      tool_calls: [
        { n: 1, tool: "mcp__barid__search", input: { text: searched.text }, decision: "allow", reason: "read-only tool", row_count: 1, digest, ms: 12.5, cost_usd: 0.0123 },
        {
          n: 2,
          tool: "mcp__relate__read_cypher",
          input: { statement: "MATCH (u:PoolUnit) RETURN u.id" },
          decision: "deny",
          reason: refusal,
          statement: "MATCH (u:PoolUnit) RETURN u.id",
          explore: true,
          ms: 3.1,
          cost_usd: 0.002,
        },
        {
          n: 3,
          tool: "mcp__relate__read_cypher",
          input: { statement: "MATCH (u:AHU {id: 'HTL-AHU-POOL'}) RETURN u.id LIMIT 1" },
          decision: "allow",
          reason: "explore mode: free read-only statement",
          statement: "MATCH (u:AHU {id: 'HTL-AHU-POOL'}) RETURN u.id LIMIT 1",
          explore: true,
          row_count: 1,
          digest: "sha256:0",
          ms: 8,
          cost_usd: 0.002,
        },
      ],
      usage: { cost_usd: 0.05, duration_ms: 42_000, input_tokens: 1000, output_tokens: 200, num_turns: 4 },
    };
    await page.route("**/data/qa-doh-hotel/sessions.json", (route) => route.fulfill({ json: { format: "barid-sessions/1", sessions: [{ judgments: [], record }] } }));

    const dock = await openAsk(page, "/tonight");
    await dock.locator('[data-question="t-pool"]').click();
    await expect(dock.locator("[data-lead]")).toHaveText("Yes. The pool hall unit keeps up: it holds its set point every evening.");
    await expect(dock.locator("[data-recorded]")).toContainText("Claude Sonnet 4.6");
    expect(await dock.locator("[data-ask-body]").evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);

    // Explore: the query the model wrote, the check that refused it in Relate's words, and the repair that ran.
    await dock.getByRole("button", { name: "Wrote its own Cypher · 2 queries · 1 refused, 1 repaired" }).click();
    await expect(dock.locator('[data-explore-step="refused"]')).toContainText("MATCH (u:PoolUnit)");
    await expect(dock.locator('[data-explore-step="refused"] [data-refusal]')).toHaveText(refusal);
    await expect(dock.locator('[data-explore-step="repaired"]')).toContainText("MATCH (u:AHU {id: 'HTL-AHU-POOL'})");
    // No catalogue check is cited, so there is no empty Evidence list.
    await expect(dock.getByRole("button", { name: /^Evidence/ })).toHaveCount(0);

    // Each step shows its time and cost as recorded; the session's total says how many statements Relate ran.
    await dock.getByRole("button", { name: /^Show your work · 3 steps · 42 s$/ }).click();
    await expect(dock.locator('li[data-step="1"] [data-step-facts]')).toHaveText("12.5 ms · $0.012");
    await expect(dock.locator('li[data-step="2"]')).toHaveAttribute("data-role", "refused");
    await expect(dock.locator("[data-usage]")).toContainText("AI cost $0.050");
    await expect(dock.locator("[data-usage]")).toContainText("2 queries, 20.5 ms in Relate");

    // A free statement is not run again in the browser, so it offers no button that cannot work.
    await dock.locator('li[data-step="3"] > button').click();
    await expect(dock.locator('li[data-step="3"]').getByRole("button", { name: "Run on your copy" })).toHaveCount(0);

    // The recorded search runs again on the copy as the catalogue's agent_search, and its digest matches.
    const step = dock.locator('li[data-step="1"]');
    await step.locator("> button").click();
    await step.getByRole("button", { name: "Run on your copy" }).click();
    const comparison = step.locator("[data-comparison]");
    await expect(comparison).toHaveAttribute("data-comparison", "same", { timeout: 20_000 });
    await expect(comparison).toContainText("Matches the recording");
    await step.getByRole("button", { name: "Cypher" }).click();
    await expect(step.locator("pre").first()).toContainText("SEARCH e IN (FULLTEXT INDEX search_entry_text");
    expect(await axe(page)).toEqual([]);
  });
});

test.describe("Ask Barid on the hotel", () => {
  test("an answer opens on its line, names the model and the hotel's own store, and shows its work", async ({ page }) => {
    const dock = await openAsk(page, "/tonight");
    const first = recorded("qa-doh-hotel")[0];
    if (!first) throw new Error("the hotel ships no answer");
    await dock.locator(`[data-question="${first.id}"]`).click();
    await expect(dock.locator("[data-lead]")).toHaveText(/^.{20,}[.!?]$/);
    await expect(dock.locator("[data-recorded]")).toContainText(modelWords(first.model));
    await expect(dock.locator("[data-recorded]")).toContainText("qa-doh-hotel.rl");
    await dock.getByRole("button", { name: new RegExp(`^Show your work · ${String(first.tool_calls.length)} steps`) }).click();
    await expect(dock.locator("li[data-step]")).toHaveCount(first.tool_calls.length);
    expect(await axe(page)).toEqual([]);
  });

  test("it lists its recorded answers, and the graph is searched and read without a model", async ({ page }) => {
    const dock = await openAsk(page, "/tonight");
    await expect(dock).toContainText("Hotel");
    const answers = recorded("qa-doh-hotel");
    expect(answers.length).toBeGreaterThan(0);
    await expect(dock.locator("[data-no-answers]")).toHaveCount(0);
    await expect(dock.locator("[data-question]")).toHaveCount(answers.length);
    await expect(dock).not.toContainText("The hotel is a sample");
    expect(await axe(page)).toEqual([]);


    await dock.locator("[data-ask-search]").fill("pool");
    const hit = dock.locator('[data-hit="HTL-AHU-POOL"]');
    await expect(hit).toBeVisible({ timeout: 20_000 });
    await hit.click();
    const affected = dock.locator('section[data-section="affected"]');
    await expect(affected.locator("[data-ring]").first()).toBeVisible({ timeout: 15_000 });
    await expect(affected).toContainText("Indoor pool and spa");
    const days = dock.locator('section[data-section="days"] a[data-day]');
    await expect(days.first()).toBeVisible({ timeout: 15_000 });
    expect(await days.count()).toBeGreaterThanOrEqual(4);
    expect(await axe(page)).toEqual([]);
  });
});
