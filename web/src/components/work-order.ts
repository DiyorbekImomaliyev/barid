import { previewOf, repairOf, worstHour, type Preview } from "@/components/twin-preview-read";
import { workOrderOf, type DecisionRecord } from "@/data/contract";
import { decisionEvent, roleName } from "@/data/fields/audit";
import { SITE } from "@/data/fields/bundle";
import { figureOf, isRunning, KIND_WORD, placeLine, standingOf, storeTime, type TodayItem } from "@/data/fields/today";
import { whereLine } from "@/data/fields/hotel";
import { HOTEL_SITE } from "@/data/hotel";
import { currentPrices, type Prices } from "@/data/prefs";
import { dayYear, int, pluralise, rough, roughly, tco2, time } from "@/lib/format";
import { moneyQar, moneyText } from "@/lib/money";
import { saveFile } from "@/lib/save-file";

/**
 * A work order as a short Markdown file for the site team, written from what the app already holds: the card, its place,
 * the figure at the viewer's prices, the twin's comfort check, the approval and the ledger event that recorded it.
 */

/** The sites by the name the top bar gives them. */
const SITE_NAME: Readonly<Record<string, string>> = { [SITE]: "QA-DOH Campus", [HOTEL_SITE]: "Hotel tower" };

/** The approval the work order follows: the decision's id, when, by which role and why. */
export type Approval = Pick<DecisionRecord, "id" | "at" | "role" | "reason">;

export interface WorkOrderInput {
  item: TodayItem;
  site: string;
  approval: Approval | null;
  /** The ledger event that recorded the approval, or null when the copy holds none. */
  event: { id: string; hash: string } | null;
  prices: Prices;
  /** The twin's preview of the fix, for its comfort check; null when the bundle has none. */
  preview: Preview | null;
}

/** At most this many ids on a line; the rest are counted. */
const IDS = 8;
const ids = (list: readonly string[]) => (list.length > IDS ? `${list.slice(0, IDS).join(", ")} and ${String(list.length - IDS)} more` : list.join(", "));

/** The equipment the fix is on: the unit, or the room groups when the card names no unit. */
function equipment({ card, place }: TodayItem): string | null {
  const unit = place?.unit && place.unit.kind !== "Zone" ? place.unit : null;
  if (unit) return `Equipment: ${KIND_WORD[unit.kind] ?? unit.kind} ${unit.id}${unit.name ? ` (${unit.name})` : ""}`;
  if (card.where.unit) return `Equipment: ${card.where.unit}`;
  return card.where.zones.length ? `Room groups: ${ids(card.where.zones)}` : null;
}

/** The electricity, the money at the viewer's prices and the CO₂, each as rough as the figure is. */
function worth(item: TodayItem, prices: Prices): string[] {
  const { card } = item;
  const figure = figureOf(card.value, isRunning(card));
  if (figure.kind === "none") return [`- Electricity: no saving estimated.${figure.note ? ` ${figure.note}` : ""}`];
  const measured = figure.basis === "measured";
  const about = measured ? "" : "about ";
  const shown = measured ? figure.kwh : roughly(figure.kwh);
  const span = figure.frame ? ` ${figure.frame}` : figure.period ? ` (${figure.period})` : "";
  const range = figure.low !== null && figure.high !== null ? ` (range ${int(figure.low)} to ${int(figure.high)} kWh)` : "";
  const lines = [
    `- Electricity: ${about}${measured ? int(figure.kwh) : rough(figure.kwh)} kWh${span}, ${measured ? "measured" : "a rough estimate"}${figure.simulated ? ", simulated" : ""}${range}`,
  ];
  const amount = moneyQar(figure.kwh, figure.qar, prices.tariff, shown);
  if (amount) {
    const rate = prices.tariff === null ? "Barid's default rate" : `QAR ${prices.tariff.toFixed(3)} per kWh, the rate you set`;
    lines.push(`- Money: ${about}${moneyText(amount, prices.currency, !measured).replace(/\u00a0/g, " ")}, at ${rate}`);
  }
  if (card.value.tco2) lines.push(`- CO₂: ${about}${tco2(measured ? card.value.tco2 : roughly(card.value.tco2))}`);
  if (figure.simulated) lines.push("- Simulated: the site is Barid's twin, not a real building, and so is this figure.");
  return lines;
}

/** What the twin said about comfort with the fix, a simulation and never a saving; the safety floor when the rule has one. */
function comfort({ card }: TodayItem, preview: Preview | null): string[] {
  const lines: string[] = [];
  if (preview?.verdict === "refused") {
    const hour = worstHour(preview.reason);
    const repair = repairOf(card, preview);
    lines.push(
      `- Comfort: the twin refuses the fix as it stands, simulated: ${pluralise(preview.refused_zones.length || 1, "room group")} out of comfort${hour ? `, most at ${hour}` : ""}.${repair ? ` Repair: ${repair}.` : ""}`,
    );
  } else if (preview?.verdict === "pass") {
    const hours =
      preview.comfort_hours_before !== undefined && preview.comfort_hours_after !== undefined
        ? `: ${int(preview.comfort_hours_before)} to ${int(preview.comfort_hours_after)} occupied hours out of band`
        : "";
    lines.push(`- Comfort: holds in the twin's preview, simulated${hours}.`);
  } else if (preview) {
    lines.push(`- Comfort: the twin's preview ${preview.verdict === "no_change" ? "has nothing left to simulate" : "does not model this fix"}.`);
  } else {
    lines.push("- Comfort: no twin preview for this card.");
  }
  if (card.finding.safety_floor) lines.push("- Safety floor: the rule guards comfort or health.");
  return lines;
}

/** The work order's file: `<work order>.md`. */
export function workOrderFile({ item, site, approval, event, prices, preview }: WorkOrderInput): { name: string; text: string } {
  const { card } = item;
  const order = workOrderOf(card);
  const { running, text: standing } = standingOf(card);
  const rooms = card.where.rooms === undefined ? null : whereLine(card);
  const at = storeTime(approval?.at);
  const rule = card.finding.rule_title ? `${card.finding.rule_title} (${card.finding.rule ?? "no rule id"})` : (card.finding.rule ?? "none");
  const lines = [
    `# Work order ${order}`,
    "",
    `- Site: ${SITE_NAME[site] ?? site}`,
    `- Card: ${card.title}`,
    `- Card id: ${card.id}`,
    `- Place: ${placeLine(item) || "not named"}`,
    ...[equipment(item)].flatMap((line) => (line ? [`- ${line}`] : [])),
    ...(rooms?.rooms ? [`- Rooms: ${rooms.rooms}${rooms.names ? ` (${rooms.names})` : ""}`] : []),
    `- Rule: ${rule}`,
    `- ${running ? standing.replace(/^Running since /, "Running since: ") : standing.replace(/^Ended /, "Ended: ")}`,
    "",
    "## What to do",
    "",
    card.recommended_action,
    "",
    "Who does it: the site team. Barid writes the work order; a person carries it out.",
    "",
    "## What it is worth",
    "",
    ...worth(item, prices),
    ...comfort(item, preview),
    "",
    "## Decision",
    "",
    approval ? `- Approved: ${at ? `${dayYear(at)}, ${time(at)} Doha time` : approval.at}, by ${roleName(approval.role)}` : "- Approved: not recorded on your copy",
    ...(approval?.reason ? [`- Reason: ${approval.reason}`] : []),
    `- Ledger event: ${event ? `${event.id}, hash ${event.hash}` : "not found on your copy"}`,
    "",
    "Barid never controls equipment: a person applies this work order on site.",
    "",
  ];
  return { name: `${order}.md`, text: lines.join("\n") };
}

/**
 * Save the work order of an approved card. The approval and its ledger event come with a fresh approval; otherwise they
 * are read from the card's own decision and the copy's ledger.
 */
export async function downloadWorkOrder(item: TodayItem, site: string, fresh?: { approval: Approval; event: { id: string; hash: string } | null }) {
  const approval = fresh?.approval ?? item.card.decision;
  const [preview, event] = await Promise.all([
    previewOf(site, item.card.id).catch(() => null),
    fresh?.event ?? (approval ? decisionEvent(site, approval.id).catch(() => null) : null),
  ]);
  const file = workOrderFile({ item, site, approval, event, prices: currentPrices(), preview });
  saveFile(file.name, file.text, "text/markdown;charset=utf-8");
}
