import { KIND_WORD, storeTime, type PathStep, type TodayItem } from "@/data/fields/today";
import type { Hop } from "@/data/paths";
import { dayYear, int, one } from "@/lib/format";
import type { HopTarget } from "@/scene/contract";

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const deg = (v: unknown) => {
  const n = num(v);
  return n === null ? null : `${Number.isInteger(n) ? String(n) : one(n)}\u00a0°C`;
};

/** The one fact a step of `web_today_path` shows, from the facts the store gave it. */
export function stepFact(step: PathStep): string {
  const d = step.detail;
  switch (step.kind) {
    // The district plant serves the campus and the hotel alike, so the fact names neither.
    case "CoolingPlant":
      return num(d.capacity_tr) === null ? "Supplies the site" : `${int(num(d.capacity_tr) ?? 0)}\u00a0TR plant, supplies the site`;
    case "ETS":
      return `Contracted ${int(num(d.contracted_tr) ?? 0)}\u00a0TR, design ΔT ${deg(d.design_delta_t_c) ?? "unknown"}`;
    case "AHU":
      return [typeof d.schedule === "string" ? `${d.schedule} timetable` : null, typeof d.outdoor_air === "string" ? `${d.outdoor_air} outdoor air` : null]
        .filter(Boolean)
        .join(", ");
    case "VAV":
      return "Sets the air to the room group";
    case "Zone":
      return `${deg(d.setpoint_c) ?? "–"} in use, ${deg(d.unoccupied_setpoint_c) ?? "–"} when empty`;
    case "Rooms": {
      // The store's use names ("open_office") in words; several uses are listed after the count.
      const uses = Array.isArray(d.uses) ? d.uses.map((u) => String(u).replace(/_/g, " ")) : [];
      const n = num(d.rooms) ?? step.ids.length;
      if (uses.length > 1) return `${String(n)} rooms: ${uses.join(", ")}`;
      return `${String(n)} ${uses[0] ?? "room"}${n === 1 || uses[0]?.endsWith("s") ? "" : "s"}`;
    }
    case "Rule":
      return typeof d.symptom === "string" ? `Flags when ${d.symptom}` : "";
    case "Finding": {
      const first = storeTime(typeof d.first_seen === "string" ? d.first_seen : null);
      const last = storeTime(typeof d.last_seen === "string" ? d.last_seen : null);
      const span = first && last ? `, ${dayYear(first)} to ${dayYear(last)}` : "";
      // A card that groups findings sums them: "49 findings, 120 episodes over 853 hours".
      const findings = num(d.findings) ?? 1;
      const episodes = num(d.episodes) ?? 0;
      const hours = Math.round(num(d.active_hours) ?? 0);
      const lead = findings > 1 ? `${int(findings)} findings, ` : "";
      return `${lead}${int(episodes)} ${episodes === 1 ? "episode" : "episodes"} over ${int(hours)} ${hours === 1 ? "hour" : "hours"}${span}`;
    }
    default:
      return "";
  }
}

/** "Air handler: LH-AHU-2": what the step is, then its name. */
export const stepTitle = (step: PathStep): string => `${KIND_WORD[step.kind] ?? step.kind}${step.name ? `: ${step.name}` : ""}`;

/** Where each step sits in the model, so the twin can frame it while the path plays. */
function targetOf(step: PathStep, item: TodayItem): HopTarget {
  const building = item.place?.building?.id ?? item.card.where.building ?? "";
  switch (step.kind) {
    case "CoolingPlant":
      return { kind: "plant" };
    case "ETS":
      return { kind: "ets", building };
    case "AHU":
      return { kind: "ahu", ahus: step.ids };
    case "Zone":
      return { kind: "zones", zones: step.ids };
    case "VAV":
    case "Rooms":
    case "Finding":
      return item.card.where.zones.length ? { kind: "zones", zones: item.card.where.zones } : { kind: "building", building };
    default:
      return { kind: "building", building };
  }
}

/** The steps as the twin and the play caption take them. */
export function hopsOf(steps: readonly PathStep[], item: TodayItem): Hop[] {
  return steps.map((s) => {
    const fact = stepFact(s);
    return { n: s.step, label: KIND_WORD[s.kind] ?? s.kind, at: targetOf(s, item), title: stepTitle(s), ids: s.ids.join(", "), fact, short: fact, role: s.kind };
  });
}
