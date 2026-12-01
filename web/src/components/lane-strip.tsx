import { ChevronDown, ChevronUp } from "lucide-react";
import { useMemo, useState } from "react";

import { stripFor } from "@/components/lane-sets";
import { EvidenceLanes } from "@/components/lanes/evidence-lanes";
import type { Episode } from "@/data/episodes";
import type { ExploreData } from "@/data/source";
import { setViewTime } from "@/data/time";
import { cn } from "@/lib/cn";

/**
 * The strip under the scene: the hours behind the selected finding, with its cursor on the app time. It names the
 * finding, says when the hours are daily rather than hourly, and folds away to give the scene the room.
 */
export function LaneStrip({ data, episode, now }: { data: Pick<ExploreData, "campus" | "series" | "daily">; episode: Episode; now: number }) {
  const [open, setOpen] = useState(true);
  const strip = useMemo(() => stripFor(data, episode), [data, episode]);
  return (
    <section aria-label="Evidence" className="flex shrink-0 flex-col border-t border-border bg-surface max-tablet:[--lane-gutter:132px]">
      <div className="flex h-(--lanes-header-h) shrink-0 items-center gap-3 pr-2 pl-4">
        <h2 className="min-w-0 flex-1 truncate type-label-14 text-text">{episode.title}</h2>
        {strip.kind === "lanes" ? (
          <button
            type="button"
            aria-expanded={open}
            aria-label={open ? "Hide the hours" : "Show the hours"}
            onClick={() => {
              setOpen((o) => !o);
            }}
            className="inline-flex size-(--control-sm) shrink-0 items-center justify-center rounded-(--radius-md) text-text-2 hover:bg-hover hover:text-text"
          >
            {open ? <ChevronDown aria-hidden className="size-(--icon)" /> : <ChevronUp aria-hidden className="size-(--icon)" />}
          </button>
        ) : null}
      </div>
      {strip.kind === "none" ? (
        <p className={cn("px-4 pb-3 type-copy-13 text-text-2")}>{strip.text}</p>
      ) : (
        <>
          {open ? <EvidenceLanes set={strip.set} tall now={now} onTime={setViewTime} rows={null} /> : null}
          {strip.note ? <p className="px-4 py-1.5 type-copy-12 text-text-2">{strip.note}</p> : null}
        </>
      )}
    </section>
  );
}
