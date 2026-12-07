import { readFileSync } from "node:fs";

import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { expect, open, test, READY_MS } from "./fixtures";
import { disk } from "./hotel-store";
import { store } from "./store";

/**
 * Charts on the store: what the page draws is checked against the bundle files on disk, read here on their own, not
 * through the page's code.
 */

const campusDir = new URL("../public/data/qa-doh-campus/", import.meta.url);
const file = (name: string): unknown => JSON.parse(readFileSync(new URL(name, campusDir), "utf8"));
const HOUR = 3_600_000;
/**
 * Plant electricity per kWh of chilled-water cooling, from the manifest on disk: the plant's kW per ton its impact
 * assumptions state, over the 3.51685 kWh of cooling in a ton-hour. The screen reads the same sentence; the two agree.
 */
const ELEC = (() => {
  const sentence = (file("manifest.json") as { impact_assumptions: string }).impact_assumptions;
  const plant = Number(/plant electricity at ([\d.]+) kW\/TR/.exec(sentence)?.[1]);
  if (!(plant > 0)) throw new Error("the manifest states no plant kW per ton");
  return plant / 3.51685;
})();

interface Hourly {
  start: string;
  streams: Record<string, (number | null)[]>;
}

/** The card Today ranks first among those that need someone and still run: the one Charts opens on. */
function firstOpenCard(): { id: string; title: string } {
  const nodes = readFileSync(new URL("nodes.jsonl", campusDir), "utf8")
    .split("\n")
    .filter(Boolean)
    .map((l) => JSON.parse(l) as { id: string; labels: string[]; props: Record<string, unknown> });
  const running = new Set(store().faults.filter((f) => f.open).map((f) => f.card));
  const cards = nodes
    .filter((n) => n.labels.includes("InboxItem") && n.props.state === "new" && running.has(n.id))
    .sort((a, b) => Number(a.props.rank) - Number(b.props.rank));
  const first = cards[0];
  if (!first) throw new Error("the bundle has no running card that needs someone");
  return { id: first.id, title: String(first.props.title) };
}

const gutter = (page: Page, row: string) => page.locator(`span[title="${row}"]`).locator("..");

/** The time cursor moved `days` days and `hours` hours on from the first hour of the window. */
async function cursorAt(page: Page, days: number, hours: number) {
  const cursor = page.getByRole("slider", { name: "Time cursor" });
  await cursor.focus();
  await page.keyboard.press("Home");
  for (let i = 0; i < days; i++) await page.keyboard.press("Shift+ArrowRight");
  for (let i = 0; i < hours; i++) await page.keyboard.press("ArrowRight");
}

const noSidewaysScroll = async (page: Page) => {
  const { scroll, client } = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }));
  expect(scroll, "the page is wider than the screen").toBeLessThanOrEqual(client);
};

const axe = async (page: Page) =>
  (await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze()).violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ") ?? ""}`);

test.describe("Charts on the campus store", () => {
  test("opens on a finding that is running now, with its evidence", async ({ page }) => {
    const expected = firstOpenCard();
    await open(page, "/charts");
    await expect(page.getByRole("button", { name: `Finding: ${expected.title}` })).toBeVisible();
    await expect(page.getByRole("region", { name: "Chart" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Evidence lanes" })).toBeVisible();
    // The clock is the store's last hour, the same as Explore's.
    await expect(page.locator("[data-clock]").first()).toHaveText(/31 Oct 2026, 23:00/);
    // The finding's own reading, from its hours, is the chart's sentence for screen readers.
    await expect(page.getByRole("region", { name: "Evidence lanes" }).locator("p.sr-only")).toContainText(/[0-9]+ (kWh|°C)/);
  });

  test("a curve's values are the bundle's for a chosen hour", async ({ page }) => {
    const hourly = file("hourly.json") as Hourly;
    const zone = "LH-L1-Z1";
    await open(page, `/charts?finding=none&building=QA-DOH-LH&zone=${zone}`);
    // Home is 25 Oct 00:00; three days and fourteen hours on is the hour from 28 Oct 14:00.
    await cursorAt(page, 3, 14);
    const i = Math.round((Date.parse("2026-10-28T14:00:00+03:00") - Date.parse(hourly.start)) / HOUR);
    const temp = hourly.streams[`${zone}.ZN_T`]?.[i];
    const meter = hourly.streams["LH-M-CHW"]?.[i];
    if (temp === undefined || temp === null || meter === undefined || meter === null) throw new Error("the bundle has no reading for that hour");
    await expect(gutter(page, "Room temp")).toContainText(`${(Math.round(temp * 10) / 10).toFixed(1)} °C`);
    const elec = meter * ELEC;
    await expect(gutter(page, "Electricity")).toContainText(`${elec.toFixed(elec < 10 ? 1 : 0)} kWh`);
    // The year by day reads the daily file the same way.
    await open(page, "/charts?finding=none&building=QA-DOH-LH&range=year");
    // By the day the cursor stands on the last day.
    const calendar = file("series.json") as { calendar: [string, string][]; meters: { id: string; days: [string, number][] }[] };
    const first = calendar.meters.find((m) => m.id === "LH-M-CHW")?.days.find(([d]) => d === calendar.calendar.at(-1)?.[0]);
    if (!first) throw new Error("the bundle has no last day for the Lecture Hall");
    await expect(gutter(page, "Electricity")).toContainText(`${(first[1] * ELEC).toFixed(0)} kWh`);
  });

  test("the selection is the URL: it comes back after a reload, and every control writes it", async ({ page }) => {
    await open(page, "/charts?finding=none&building=QA-DOH-LH&zone=LH-L1-Z1&range=month&show=temp,classes&ref=0");
    await expect(page.getByRole("button", { name: "Building: Lecture Hall" })).toBeVisible();
    await expect(page.getByRole("radio", { name: "1–31 Oct" })).toBeChecked();
    const rows = page.getByRole("toolbar", { name: "Rows" });
    await expect(rows.getByRole("button", { name: "Room temp" })).toHaveAttribute("aria-pressed", "true");
    await expect(rows.getByRole("button", { name: "Cooling" })).toHaveAttribute("aria-pressed", "false");
    await expect(page.getByRole("button", { name: "Targets" })).toHaveAttribute("aria-pressed", "false");

    await page.reload();
    await expect(page.locator("#root")).toHaveAttribute("data-ready", "true", { timeout: READY_MS });
    await expect(page.getByRole("radio", { name: "1–31 Oct" })).toBeChecked();
    await expect(rows.getByRole("button", { name: "Room temp" })).toHaveAttribute("aria-pressed", "true");

    const query = () => new URLSearchParams(page.url().split("?")[1] ?? "");
    await rows.getByRole("button", { name: "Cooling" }).click();
    await expect.poll(() => query().get("show")).toBe("cooling,classes,temp");
    expect(query().get("building")).toBe("QA-DOH-LH");
    expect(query().get("zone")).toBe("LH-L1-Z1");
    // The week is the default window, so it is not written; a new window shows every row again.
    await page.getByRole("radio", { name: "25–31 Oct" }).click();
    await expect.poll(() => query().get("range")).toBeNull();
    expect(query().get("show")).toBeNull();
  });

  test("a link to one day opens the range that holds it, with the cursor on that day", async ({ page }) => {
    await open(page, "/charts?building=QA-DOH-LH&day=2026-10-13");
    await expect(page.getByRole("button", { name: "Building: Lecture Hall" })).toBeVisible();
    await expect(page.getByRole("radio", { name: "1–31 Oct" })).toBeChecked();
    await expect(page.getByRole("button", { name: /^Finding: No finding/ })).toBeVisible();
    await expect(page.getByRole("slider", { name: "Time cursor" })).toHaveAttribute("aria-valuetext", /13 Oct/);
  });

  test("a second place goes on the same rows", async ({ page }) => {
    await open(page, "/charts?finding=none&building=QA-DOH-LH");
    await page.getByRole("button", { name: /^Compare with/ }).click();
    await page.getByRole("menuitemradio", { name: "Engineering Laboratories" }).click();
    await expect(page).toHaveURL(/vs=QA-DOH-ENG/);
    await expect(gutter(page, "Electricity").locator("..").getByText("Engineering Laboratories").first()).toBeVisible();
  });

  test("axe finds nothing serious, and the phone width holds", async ({ page }) => {
    await open(page, "/charts");
    await expect(page.getByRole("region", { name: "Evidence lanes" })).toBeVisible();
    expect(await axe(page)).toEqual([]);
    await noSidewaysScroll(page);
    await open(page, "/charts?range=year");
    expect(await axe(page)).toEqual([]);
    await noSidewaysScroll(page);
  });
});

test.describe("Charts on the hotel store", () => {
  test("shows the rooms of an open card, from the hotel's own readings, and none of the campus", async ({ page }) => {
    const hotel = disk();
    const card = hotel.cards.find((c) => c.state === "new" && c.open && c.openZones.length);
    if (!card) throw new Error("the hotel bundle has an open card that needs someone");
    await open(page, "/charts?site=hotel");
    await expect(page.getByRole("button", { name: `Finding: ${card.title}` })).toBeVisible();
    // The room is one of the card's open rooms.
    const room = page.getByRole("button", { name: /^Room: Room \d+/ });
    const number = /Room (\d+)/.exec((await room.getAttribute("aria-label")) ?? "")?.[1];
    const chosen = hotel.rooms.find((r) => r.number === number);
    expect(chosen && card.openZones.includes(chosen.zone), `room ${String(number)} is on the card`).toBe(true);
    // The rows are the hotel's: temperature, humidity, occupancy and the tower's cooling; no air units or classes.
    const rows = page.getByRole("toolbar", { name: "Rows" });
    await expect(rows.getByRole("button")).toHaveText(["Room temp", "Humidity", "Occupancy", "Cooling"]);
    // The cursor stands on the last hour (22:00 to 23:00): the gutter reads the room's readings for it.
    const at = hotel.readingAt(chosen?.zone ?? "", 22);
    await expect(gutter(page, "Room temp")).toContainText(`${(Math.round(at.temp * 10) / 10).toFixed(1)} °C`);
    await expect(gutter(page, "Humidity")).toContainText(`${String(Math.round(at.rh))} %`);
    // The tower's electricity for cooling at that hour (the last-but-one reading: the last is 23:00 to 24:00) is its
    // meter's cooling at the hotel manifest's own plant factor.
    const hotelDir = new URL("../public/data/qa-doh-hotel/", import.meta.url);
    const hotelFile = (name: string): unknown => JSON.parse(readFileSync(new URL(name, hotelDir), "utf8"));
    const sentence = (hotelFile("manifest.json") as { impact_assumptions: string }).impact_assumptions;
    const factor = Number(/plant electricity at ([\d.]+) kW\/TR/.exec(sentence)?.[1]) / 3.51685;
    const tower = (hotelFile("hourly.json") as Hourly).streams["HTL-M-CHW"]?.at(-2);
    if (tower === undefined || tower === null || !(factor > 0)) throw new Error("the hotel bundle has no last hour for its meter, or no plant factor");
    const elec = tower * factor;
    await expect(gutter(page, "Electricity")).toContainText(`${elec.toFixed(elec < 10 ? 1 : 0)} kWh`);
    const text = await page.locator("main").innerText();
    for (const campus of ["Lecture Hall", "Engineering", "Library", "Administration"]) expect(text).not.toContain(campus);
    await expect(page.locator("[data-clock]").first()).toHaveText(/31 Oct 2026, 23:00/);
    expect(await axe(page)).toEqual([]);
    await noSidewaysScroll(page);
  });

  test("the year is the tower's cooling by day, and a room's rows are not offered there", async ({ page }) => {
    await open(page, "/charts?site=hotel&range=year");
    await expect(page.getByRole("toolbar", { name: "Rows" }).getByRole("button")).toHaveText(["Cooling"]);
    await expect(page.getByRole("button", { name: /^Room:/ })).toHaveCount(0);
    expect(await page.locator("main").innerText()).not.toContain("Lecture Hall");
  });
});
