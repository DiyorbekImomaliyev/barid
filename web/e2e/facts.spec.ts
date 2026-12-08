import { collect, disagreements, type Snapshot } from "./facts";
import { expect, open, test } from "./fixtures";

test.skip(({ isMobile }) => isMobile, "figures do not depend on the viewport; the desktop project reads them");

const PAGES = ["/today", "/today?list=all", "/explore", "/charts", "/charts?range=year", "/savings", "/audit", "/settings", "/help", "/tonight", "/savings?site=hotel", "/audit?site=hotel"];

test("one fact shows one value on every screen", async ({ page }) => {
  const snapshots: Snapshot[] = [];
  const reviews = new Set<string>();
  for (const route of PAGES) {
    await open(page, route);
    snapshots.push(await collect(page, route));
    if (route === "/today?list=all") {
      for (const href of await page.locator('a[href*="/review"]').evaluateAll((as) => as.map((a) => a.getAttribute("href") ?? ""))) {
        reviews.add(href.replace(/^#/, ""));
      }
    }
  }
  expect(reviews.size, "the findings listed on Today").toBeGreaterThan(0);
  for (const review of reviews) {
    await open(page, review);
    snapshots.push(await collect(page, review));
  }
  expect(disagreements(snapshots)).toEqual([]);
  // The check must not pass on an empty read: every card figure a screen shows is a tagged fact, there are many, and
  // the screens tag more than the cards' figures (savings, readings).
  const facts = snapshots.reduce((n, s) => n + s.facts.length, 0);
  const tagged = new Set(snapshots.flatMap((s) => s.facts.map(([key]) => key)));
  const shown = new Set(snapshots.flatMap((s) => s.headlines.filter((h) => h.kwh !== null && h.fact.startsWith("card.")).map((h) => h.fact)));
  expect(shown.size, "card figures shown").toBeGreaterThan(5);
  for (const key of shown) expect(tagged.has(key), `${key} is tagged`).toBe(true);
  expect(facts, "tagged figures read").toBeGreaterThan(shown.size);
});

test("the check fails when one fact shows two values on two screens", async ({ page }) => {
  await open(page, "/today");
  const real = await collect(page, "/today");
  expect(real.facts.length).toBeGreaterThan(0);
  expect(disagreements([real])).toEqual([]);

  // The same page, doctored: the first tagged figure now reads a different number.
  await page.evaluate(() => {
    const el = document.querySelector("[data-fact]");
    if (el) el.textContent = "999,999";
  });
  const doctored = await collect(page, "/today (doctored)");
  const [key] = real.facts[0] ?? [""];
  const found = disagreements([real, doctored]);
  expect(found.some((p) => p.startsWith(`MISMATCH ${key}:`))).toBe(true);
});

test("the check fails when a headline names two periods or leaves kWh", () => {
  const base: Snapshot = {
    page: "doctored",
    facts: [],
    bases: [],
    words: "",
    headlines: [{ id: "J-1", fact: "k", frame: "a year, this year", basis: "measured", kwh: "100", qar: "13", text: "100 kWh a year, this year" }],
  };
  const found = disagreements([base]);
  expect(found.some((p) => p.startsWith("PERIOD"))).toBe(true);
  const noKwh = disagreements([{ ...base, headlines: [{ id: "J-1", fact: "k", frame: "a year", basis: "measured", kwh: "100", qar: "13", text: "QAR 13 a year" }] }]);
  expect(noKwh.some((p) => p.startsWith("KWH"))).toBe(true);
});
