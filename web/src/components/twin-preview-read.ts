import { usePromise } from "@/data/fields/ask-graph";
import { bundleFile } from "@/data/fields/bundle";
import type { InboxCard } from "@/data/contract";

/** One card's twin preview as the bundle's `previews.json` carries it (`barid-previews/1`); figures absent unless run. */
export interface Preview {
  verdict: "pass" | "refused" | "no_change" | "not_modelled";
  reason: string;
  window_start: string;
  window_end: string;
  kwh?: number;
  kwh_low?: number;
  kwh_high?: number;
  comfort_hours_before?: number;
  comfort_hours_after?: number;
  humid_hours_before?: number;
  humid_hours_after?: number;
  refused_zones: string[];
}

/** The site's previews by card or intervention id, or null when its bundle carries none. */
async function previewsOf(site: string): Promise<Record<string, Preview> | null> {
  const manifest = (await bundleFile("manifest.json", site)) as {
    files?: { previews?: string };
  } | null;
  const file = manifest?.files?.previews;
  if (!file) return null;
  const json = (await bundleFile(file, site)) as {
    format?: string;
    previews?: Record<string, Preview>;
  } | null;
  return json?.format === "barid-previews/1" ? (json.previews ?? null) : null;
}

/** The card's preview read once, outside a render; null when the bundle has none for it. */
export async function previewOf(site: string, card: string): Promise<Preview | null> {
  return (await previewsOf(site))?.[card] ?? null;
}

/** The card's preview, or null while it loads or when the bundle has none for it. */
export function usePreview(site: string, card: string): Preview | null {
  const read = usePromise(`previews|${site}`, () => previewsOf(site));
  return read.phase === "ready" ? (read.value?.[card] ?? null) : null;
}

/**
 * The repair a refused fix's rule allows, in the building's words: each of these rules turns cooling off outside the
 * hours people use a place, and lets it start ahead of them (the timetable's pre-cooling lead, a booking's two hours).
 * A rule not named here lists no repair, and the fix can only be approved as it stands.
 */
const REPAIR: Readonly<Record<string, string>> = {
  ahu_cooling_on_weekend: "pre-cool before people arrive",
  ahu_cooling_ramadan_offhours: "pre-cool before people arrive",
  ahu_fan_on_unoccupied: "pre-cool before people arrive",
  zone_overcooled_unscheduled: "pre-cool before a class",
  function_space_unbooked_cooling: "cool from two hours before each booking",
};

/** The hour the guard saw most often out of band, as its reason names it ("Sun 07:00"); null when it names none. */
export function worstHour(reason: string): string | null {
  return /most at ([^,)]+)/.exec(reason)?.[1]?.trim() ?? null;
}

/** The repair the card's rule allows when the twin refuses its fix; null when it passes or the rule lists none. */
export function repairOf(card: InboxCard, preview: Preview | null): string | null {
  if (preview?.verdict !== "refused" || !card.finding.rule) return null;
  return REPAIR[card.finding.rule] ?? null;
}
