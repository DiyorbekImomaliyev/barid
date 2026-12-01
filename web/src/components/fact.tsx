import type { F } from "@/data/facts";
import { cn } from "@/lib/cn";

/** A shared figure: rendered from src/data/facts.ts and tagged so a figure check can compare screens. */
export function Fact({ f, className }: { f: F; className?: string }) {
  return (
    <span data-fact={f.key} className={cn("tabular", className)}>
      {f.text}
    </span>
  );
}
