import { StoreQueryChip } from "@/components/query-chip";
import { usePromise } from "@/data/fields/ask-graph";
import { bundleFile } from "@/data/fields/bundle";
import { cn } from "@/lib/cn";
import { int } from "@/lib/format";

/** One card's twin preview as the bundle's `previews.json` carries it (`barid-previews/1`); figures absent unless run. */
interface Preview {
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
  const manifest = (await bundleFile("manifest.json", site)) as { files?: { previews?: string } } | null;
  const file = manifest?.files?.previews;
  if (!file) return null;
  const json = (await bundleFile(file, site)) as { format?: string; previews?: Record<string, Preview> } | null;
  return json?.format === "barid-previews/1" ? (json.previews ?? null) : null;
}

/** "a year" for a window of a year, else its days. */
function windowWords(p: Preview): string {
  const days = Math.round((Date.parse(p.window_end) - Date.parse(p.window_start)) / 86_400_000) + 1;
  return days >= 364 && days <= 366 ? "a year" : `over ${String(days)} days`;
}

/**
 * What Barid's twin said the fix would do before anyone decides, under the card's own figure: the electricity it avoids
 * over the window with its range across weathers (or how much more it uses), and the comfort check beside it. A
 * simulation, never a saving; a refused preview names the rooms in the warning colour, and approval stays possible.
 */
export function TwinPreview({ site, card }: { site: string; card: string }) {
  const read = usePromise(`previews|${site}`, () => previewsOf(site));
  const p = read.phase === "ready" ? read.value?.[card] : undefined;
  if (!p) return null;
  const chip = <StoreQueryChip query="agent_whatif_preview" params={{ id: card, limit: 5 }} label="Twin preview" />;
  const label = <span className="type-label-12 text-text-3">Twin preview, simulated</span>;
  if (p.verdict === "no_change" || p.verdict === "not_modelled" || p.kwh === undefined)
    return (
      <p data-preview={p.verdict} className="flex flex-wrap items-center gap-x-2 gap-y-1 type-copy-12 text-text-3">
        {label}
        <span className="text-pretty">{p.reason}</span>
      </p>
    );
  const more = p.kwh < 0;
  const refused = p.verdict === "refused";
  const humid = p.humid_hours_before !== undefined && p.humid_hours_after !== undefined;
  return (
    <div data-preview={p.verdict} className="flex flex-col gap-0.5">
      <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1 type-copy-13 text-text-2">
        {label}
        {more ? (
          <span>
            uses <span className="tabular text-text">{int(-p.kwh)}</span>&nbsp;kWh more {windowWords(p)}
          </span>
        ) : (
          <span>
            <span className="tabular text-text">{int(p.kwh)}</span>&nbsp;kWh {windowWords(p)}
            {p.kwh_low !== undefined && p.kwh_high !== undefined ? (
              <span className="tabular text-text-3">
                {" "}
                ({int(p.kwh_low)} to {int(p.kwh_high)} across weathers)
              </span>
            ) : null}
          </span>
        )}
        {chip}
      </p>
      {p.comfort_hours_before !== undefined && p.comfort_hours_after !== undefined ? (
        <p data-comfort="" className={cn("type-copy-12 tabular", refused ? "text-waste-fg" : "text-text-2")}>
          Comfort: {int(p.comfort_hours_before)} → {int(p.comfort_hours_after)} occupied hours out of band
          {humid ? `; humid: ${int(p.humid_hours_before ?? 0)} → ${int(p.humid_hours_after ?? 0)} hours` : ""}
        </p>
      ) : null}
      {refused ? <p className="max-w-(--measure) type-copy-12 text-pretty text-waste-fg">{p.reason}</p> : null}
    </div>
  );
}
