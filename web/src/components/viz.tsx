import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

/** A header count: icon, number, one or two words. */
export function Stat({ icon, value, word, more, className }: { icon?: ReactNode; value: ReactNode; word: string; more?: string; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap", className)}>
      {icon}
      <span className="type-label-14 font-semibold text-text tabular">{value}</span>
      <span className="type-copy-13 text-text-2">
        {word}
        {more ? <span className="sr-only"> ({more})</span> : null}
      </span>
    </span>
  );
}
