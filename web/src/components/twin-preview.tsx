import { TriangleAlert } from "lucide-react";

import { StoreQueryChip } from "@/components/query-chip";
import { InfoMark } from "@/components/ui/popover";
import { repairOf, usePreview, type Preview } from "@/components/twin-preview-read";
import type { InboxCard } from "@/data/contract";
import { int, pluralise } from "@/lib/format";

/** "a year" for a window of a year, else its days. */
function windowWords(p: Preview): string {
  const days = Math.round((Date.parse(p.window_end) - Date.parse(p.window_start)) / 86_400_000) + 1;
  return days >= 364 && days <= 366 ? "a year" : `over ${String(days)} days`;
}

/** The hour the guard saw most often out of band, as its reason names it ("Sun 07:00"); null when it names none. */
function worstHour(reason: string): string | null {
  return /most at ([^,)]+)/.exec(reason)?.[1]?.trim() ?? null;
}

/** Why the card's figure and the twin's differ, in one line. */
const WHY_TWO = "Not the card's estimate: a whole simulated year with the fix.";

/**
 * What Barid's twin said the fix would do before anyone decides, under the card's own figure. A refusal by the comfort
 * guard leads: the room groups and the hour it fails, and the repair the rule allows. Then the twin's electricity over
 * the window (or how much more the fix uses) with one line on why it is not the card's estimate; comfort hours, the
 * range across weathers and the guard's full reason sit behind the mark. A simulation, never a saving.
 */
export function TwinPreview({ site, card }: { site: string; card: InboxCard }) {
  const p = usePreview(site, card.id);
  if (!p) return null;
  const chip = <StoreQueryChip query="agent_whatif_preview" params={{ id: card.id, limit: 5 }} label="Twin preview" />;
  if (p.verdict === "no_change" || p.verdict === "not_modelled" || p.kwh === undefined)
    return (
      <p data-preview={p.verdict} className="flex flex-wrap items-center gap-x-2 gap-y-1 type-copy-12 text-text-3">
        <span className="type-label-12">Twin preview, simulated:</span>
        {p.verdict === "no_change" ? "nothing left to simulate" : "not modelled"}
        <InfoMark label="About the twin preview">
          <p className="type-copy-13 text-pretty text-text">{p.reason}</p>
        </InfoMark>
      </p>
    );
  const more = p.kwh < 0;
  const refused = p.verdict === "refused";
  const repair = repairOf(card, p);
  const hour = worstHour(p.reason);
  const humid = p.humid_hours_before !== undefined && p.humid_hours_after !== undefined;
  const detail = (
    <InfoMark label="About the twin preview">
      <div className="flex flex-col gap-2">
        {p.kwh_low !== undefined && p.kwh_high !== undefined && !more ? (
          <p className="type-copy-13 tabular text-text">
            {int(p.kwh_low)} to {int(p.kwh_high)}&nbsp;kWh across the year&rsquo;s weathers.
          </p>
        ) : null}
        {p.comfort_hours_before !== undefined && p.comfort_hours_after !== undefined ? (
          <p data-comfort="" className="type-copy-13 tabular text-text">
            Comfort: {int(p.comfort_hours_before)} → {int(p.comfort_hours_after)} occupied hours out of band
            {humid ? `; humid: ${int(p.humid_hours_before ?? 0)} → ${int(p.humid_hours_after ?? 0)} hours` : ""}
          </p>
        ) : null}
        <p className="type-copy-12 text-pretty text-text-2">{p.reason}</p>
      </div>
    </InfoMark>
  );
  return (
    <div data-preview={p.verdict} className="flex flex-col gap-1.5">
      {refused ? (
        <section aria-label="The twin refuses this fix" className="flex flex-col gap-0.5 border-l-2 border-waste-fg pl-3">
          <p className="flex items-center gap-1.5 type-label-14 text-waste-fg">
            <TriangleAlert aria-hidden className="size-(--icon-sm) shrink-0" />
            The twin refuses this fix
          </p>
          <p className="type-copy-13 text-pretty text-text">
            {pluralise(p.refused_zones.length || 1, "room group")} out of comfort{hour ? `, most at ${hour}` : ""}.{repair ? ` Repair: ${repair}.` : ""}
          </p>
        </section>
      ) : null}
      <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1 type-copy-13 text-text-2">
        {chip}
        {more ? (
          <span>
            uses <span className="tabular text-text">{int(-p.kwh)}</span>
            &nbsp;kWh more {windowWords(p)}
          </span>
        ) : (
          <span>
            <span className="tabular text-text">{int(p.kwh)}</span>&nbsp;kWh {windowWords(p)}
          </span>
        )}
        {refused ? null : <span className="text-text-3">· comfort holds</span>}
        {detail}
      </p>
      <p className="max-w-(--measure) type-copy-12 text-pretty text-text-3">{WHY_TWO}</p>
    </div>
  );
}
