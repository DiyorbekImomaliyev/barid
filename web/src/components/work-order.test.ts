import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import type { Preview } from "@/components/twin-preview-read";
import { workOrderOf } from "@/data/contract";
import { auditOf } from "@/data/fields/audit";
import { itemsOf, type TodayItem } from "@/data/fields/today";
import type { Prices } from "@/data/prefs";
import type { Row } from "@/relate/types";

import { workOrderFile, type Approval } from "./work-order";

/** A site's first view: the very rows Today, Tonight and Audit draw before the copy opens. */
function firstView(site: string) {
  const path = fileURLToPath(new URL(`../../public/data/${site}/first-view.json`, import.meta.url));
  const { answers } = JSON.parse(readFileSync(path, "utf8")) as { answers: { query: string; rows: Row[] }[] };
  const rows = (query: string) => ({ rows: answers.find((a) => a.query === query)?.rows ?? [] });
  const previews = JSON.parse(readFileSync(fileURLToPath(new URL(`../../public/data/${site}/previews.json`, import.meta.url)), "utf8")) as {
    previews: Record<string, Preview>;
  };
  return { items: itemsOf(rows("agent_inbox"), rows("web_today_context")), chain: auditOf(rows("web_audit_events")).chain, previews: previews.previews };
}

const pick = (items: readonly TodayItem[], test: (i: TodayItem) => boolean) => {
  const found = items.find(test);
  if (!found) throw new Error("no such card in the first view");
  return found;
};

const STORE_RATE: Prices = { tariff: null, currency: "USD" };

describe("a work order, written from the card the app holds", () => {
  const hotel = firstView("qa-doh-hotel");
  const campus = firstView("qa-doh-campus");

  it("carries the hotel's approved card: place, rooms, rule, action, figure, approval and its ledger event", () => {
    const item = pick(hotel.items, (i) => i.card.decision?.id === "D-approve-htl-upper-setback");
    const { card } = item;
    const event = hotel.chain.find((e) => e.kind === "decided" && e.subject === card.decision?.id) ?? null;
    expect(event?.hash).toMatch(/^sha256:[0-9a-f]{64}$/);
    const { name, text } = workOrderFile({ item, site: "qa-doh-hotel", approval: card.decision, event, prices: STORE_RATE, preview: hotel.previews[card.id] ?? null });
    expect(name).toBe(`${workOrderOf(card)}.md`);
    expect(text.split("\n")[0]).toBe(`# Work order ${workOrderOf(card)}`);
    for (const line of [
      "- Site: Hotel tower",
      `- Card: ${card.title}`,
      `- Card id: ${card.id}`,
      "- Place: Levels 18–23",
      "- Rooms: 72 rooms, 69 open now (Room 1801, Room 1802, Room 1803, Room 1805, Room 1806, and 67 more)",
      `- Rule: ${card.finding.rule_title ?? ""} (guest_room_rented_setback)`,
      card.recommended_action,
      "Who does it: the site team. Barid writes the work order; a person carries it out.",
      "- Electricity: about 3,000 kWh a year, a rough estimate, simulated (range 1,068 to 7,563 kWh)",
      "- Money: about $110, at Barid's default rate",
      "- CO₂: about 1.4 t CO₂",
      "- Simulated: the site is Barid's twin, not a real building, and so is this figure.",
      "- Approved: 28 Oct 2026, 10:00 Doha time, by Chief engineer",
      `- Reason: ${card.decision?.reason ?? ""}`,
      `- Ledger event: ${event?.id ?? ""}, hash ${event?.hash ?? ""}`,
      "Barid never controls equipment: a person applies this work order on site.",
    ])
      expect(text).toContain(line);
    expect(text).toMatch(/^- Running since: \d+ \w{3} \d{4}$|^- Ended: \d+ \w{3} \d{4}$/m);
    expect(text).toMatch(/^- Comfort: /m);
  });

  it("prices the figure at the rate the viewer set, in the currency chosen", () => {
    const item = pick(hotel.items, (i) => i.card.decision?.id === "D-approve-htl-upper-setback");
    const { text } = workOrderFile({ item, site: "qa-doh-hotel", approval: item.card.decision, event: null, prices: { tariff: 0.2, currency: "QAR" }, preview: null });
    expect(text).toContain("- Money: about QAR 600, at QAR 0.200 per kWh, the rate you set");
    expect(text).toContain("- Ledger event: not found on your copy");
    expect(text).toContain("- Comfort: no twin preview for this card.");
  });

  it("names the campus unit, the twin's comfort check (a simulation, never a saving) and a fresh approval", () => {
    const item = pick(campus.items, (i) => i.card.id === "C-ahu_cooling_on_weekend:ADM-AHU-1:20261003T0700");
    const preview = campus.previews[item.card.id] ?? null;
    expect(preview).not.toBeNull();
    const approval: Approval = { id: "D-cmd-1", at: "2026-12-09T07:42:00Z", role: "facility-manager", reason: null };
    const { text } = workOrderFile({ item, site: "qa-doh-campus", approval, event: { id: "E-qa-doh-campus-99", hash: `sha256:${"a".repeat(64)}` }, prices: STORE_RATE, preview });
    expect(text).toContain("- Site: QA-DOH Campus");
    expect(text).toContain("- Place: Administration air unit 1, Administration, levels 0 and 1");
    expect(text).toContain("- Equipment: Air unit ADM-AHU-1 (Reception, services hall and board room)");
    expect(text).toContain("- Approved: 9 Dec 2026, 10:42 Doha time, by Facility manager");
    expect(text).not.toContain("- Reason:");
    const comfort = text.split("\n").find((l) => l.startsWith("- Comfort: ")) ?? "";
    expect(comfort).toMatch(/simulated|twin's preview/);
    expect(comfort).not.toMatch(/sav/i);
  });

  it("says when there is no saving to estimate, and prices nothing", () => {
    const item = pick(campus.items, (i) => i.card.value.basis === "none");
    const { text } = workOrderFile({ item, site: "qa-doh-campus", approval: null, event: null, prices: STORE_RATE, preview: null });
    expect(text).toContain("- Electricity: no saving estimated.");
    expect(text).not.toContain("- Money:");
    expect(text).toContain("- Approved: not recorded on your copy");
  });
});
