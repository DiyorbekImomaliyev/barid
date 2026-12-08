/**
 * The twin preview on Review: under the card's own figure, what the twin said the fix would do, read from the bundle's
 * `previews.json` and drawn as the bundle has it: a simulation, never a saving; a refused preview in the warning colour
 * with its reason; a fix that uses more electricity says so.
 */
import type { APIRequestContext } from "@playwright/test";

import { expect, open, test } from "./fixtures";

interface Preview {
  verdict: string;
  reason: string;
  kwh?: number;
  kwh_low?: number;
  kwh_high?: number;
  comfort_hours_before?: number;
  comfort_hours_after?: number;
  humid_hours_before?: number;
}

const n = (x: number) => Math.round(x).toLocaleString("en-US");

async function previews(request: APIRequestContext, site: string): Promise<Record<string, Preview>> {
  return (
    (await (await request.get(`/data/${site}/previews.json`)).json()) as {
      previews: Record<string, Preview>;
    }
  ).previews;
}

const CASES = [
  ["qa-doh-campus", "C-zone_too_cold:ENG-L1-Z2:20260906T1600", ""],
  ["qa-doh-campus", "C-ahu_cooling_on_weekend:ADM-AHU-1:20261003T0700", ""],
  ["qa-doh-hotel", "C-guest_room_humidity_high:HTL-Z906:20260925T0200", "?site=hotel"],
] as const;

for (const [site, card, query] of CASES) {
  test(`${site}: ${card.split(":")[0] ?? card} shows its twin preview as the bundle holds it`, async ({ page, request }) => {
    const p = (await previews(request, site))[card];
    if (p?.kwh === undefined) throw new Error(`the bundle has no figures for ${card}`);
    await open(page, `/findings/${encodeURIComponent(card)}/review${query}`);
    const line = page.locator(`[data-preview="${p.verdict}"]`);
    await expect(line).toContainText("Twin preview");
    await expect(line).toContainText("simulated");
    // One line says why the twin's figure is not the card's estimate.
    await expect(line).toContainText("Not the card's estimate");
    if (p.kwh < 0) await expect(line).toContainText(`uses ${n(-p.kwh)} kWh more`);
    else await expect(line).toContainText(`${n(p.kwh)} kWh`);
    expect((await line.innerText()).toLowerCase()).not.toContain("saving");
    if (p.verdict === "refused") {
      // A refusal leads, with the repair the rule allows, and Approve says what it does.
      await expect(line.getByRole("region", { name: "The twin refuses this fix" })).toContainText("Repair:");
      await expect(page.getByRole("button", { name: /^Approve with the repair/ })).toBeEnabled();
      await expect(page.getByRole("button", { name: "As it stands" })).toBeEnabled();
    } else await expect(page.getByRole("button", { name: /^Approve/ })).toHaveText(/^Approve\s*A$/);
    // Comfort hours and the guard's full reason are one click away.
    await line.getByRole("button", { name: "About the twin preview" }).click();
    const about = page.getByRole("dialog", { name: "About the twin preview" });
    await expect(about.locator("[data-comfort]")).toContainText(
      `Comfort: ${n(p.comfort_hours_before ?? 0)} → ${n(p.comfort_hours_after ?? 0)} occupied hours out of band`,
    );
    if (p.humid_hours_before !== undefined) await expect(about.locator("[data-comfort]")).toContainText("humid:");
    await expect(about).toContainText(p.reason);
  });
}

test("Expected effect names the meter the place's measurement plan names", async ({ page }) => {
  // A Lecture Hall room group the air-unit fix was measured on: its plan names the unit's own meter, not the building's.
  await open(page, `/findings/${encodeURIComponent("C-zone_overcooled_unscheduled:LH-L1-Z3:20240623T1200")}/review`);
  const sheet = page.getByRole("complementary", { name: "Decide" });
  await expect(sheet).toContainText("Measured on the unit's own meter.");
  // The meter's id is in the decision record, not in the sentence.
  await sheet.getByRole("button", { name: "Decision record" }).click();
  await expect(sheet).toContainText("measured on    LH-AHU-2-M-CHW");
});
