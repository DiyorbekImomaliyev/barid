import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { useEffect, type ReactNode } from "react";

import { cn } from "@/lib/cn";
import type { Hop } from "@/data/paths";
import type { usePlay } from "@/components/use-play";

/**
 * "Show why": each step is a name and one fact; no ids, no query chip (the evidence sits on Review).
 * ▷ means time only, so the walk has no play button: it advances by itself, the arrows step it, Space pauses it.
 * `compact` is for Review, where the step list beside the model already shows each fact: only the controls and
 * the progress show on the canvas, and the fact is announced to screen readers.
 */
export function PlayCaption({
  hops,
  play,
  end,
  compact = false,
  className,
}: {
  hops: Hop[];
  play: ReturnType<typeof usePlay>;
  end?: ReactNode;
  compact?: boolean;
  /** Where the card sits, when the top left is taken (Connections' column headers). */
  className?: string;
}) {
  const hop = hops.find((h) => h.n === play.active);
  const { step, stop, toggle } = play;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLElement && e.target.closest("input, textarea, [role=slider]")) return;
      if (e.key === "ArrowRight") step(1);
      else if (e.key === "ArrowLeft") step(-1);
      else if (e.key === "Escape") stop();
      else if (e.key === " ") toggle();
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [step, stop, toggle]);
  if (!hop) return null;
  const last = hop.n === hops.length;
  const btn =
    "inline-flex size-(--control-sm) items-center justify-center rounded-(--radius-md) text-text-2 hover:bg-hover hover:text-text disabled:text-text-disabled";
  return (
    <section
      aria-label="Why Barid thinks so"
      className={cn(
        "absolute top-3 left-4 z-(--z-labels) flex flex-col gap-2 rounded-(--radius-md) border border-border bg-raised shadow-e2",
        compact ? "py-1.5 pr-1.5 pl-3" : "w-(--caption-w) p-3",
        className,
      )}
    >
      <div className="flex items-center gap-2">
        <span className="type-copy-12 tabular text-text-2">
          Step {hop.n} of {hops.length}
        </span>
        <span className="ml-auto flex items-center">
          <button type="button" className={btn} aria-label="Previous step" disabled={hop.n === 1} onClick={() => step(-1)}>
            <ChevronLeft aria-hidden className="size-(--icon)" />
          </button>
          <button type="button" className={btn} aria-label="Next step" disabled={last} onClick={() => step(1)}>
            <ChevronRight aria-hidden className="size-(--icon)" />
          </button>
          <button type="button" className={btn} aria-label="Close" onClick={stop}>
            <X aria-hidden className="size-(--icon)" />
          </button>
        </span>
      </div>
      <div aria-live="polite" className={compact ? "sr-only" : undefined}>
        <p className="type-label-14 text-text">{hop.title}</p>
        <p className="mt-0.5 type-copy-14 text-text-2">{hop.fact}</p>
      </div>
      {!compact && last && end ? <div className="flex justify-end">{end}</div> : null}
      <div className="flex gap-1" aria-hidden>
        {hops.map((h) => (
          <span key={h.n} className={h.n <= hop.n ? "h-0.5 flex-1 rounded-(--radius-full) bg-accent" : "h-0.5 flex-1 rounded-(--radius-full) bg-overlay"} />
        ))}
      </div>
    </section>
  );
}
