import { Lightbulb, X } from "lucide-react";
import type { CSSProperties, ReactNode } from "react";

import { hintDone, hintVisible, useTourState } from "@/components/tour-store";
import { cn } from "@/lib/cn";

/**
 * One small one-time hint for a secondary feature (the time bar, the site menu). It appears after the
 * tour, one per screen, and is gone for good after the feature's first use or its close button.
 */
export function Hint({ id, children, className, style }: { id: string; children: ReactNode; className?: string; style?: CSSProperties }) {
  const s = useTourState();
  if (!hintVisible(s, id)) return null;
  return (
    <div
      role="note"
      style={style}
      className={cn(
        "absolute z-(--z-popover) flex items-center gap-2 rounded-(--radius-full) border border-accent bg-raised py-1 pr-1 pl-2.5 type-copy-12 whitespace-nowrap text-text shadow-e2",
        className,
      )}
    >
      <Lightbulb aria-hidden className="size-(--icon-sm) text-accent" />
      {children}
      <button
        type="button"
        aria-label="Dismiss hint"
        onClick={() => {
          hintDone(id);
        }}
        className="inline-flex size-5 items-center justify-center rounded-(--radius-full) text-text-3 hover:bg-hover hover:text-text"
      >
        <X aria-hidden className="size-(--icon-sm)" />
      </button>
    </div>
  );
}
