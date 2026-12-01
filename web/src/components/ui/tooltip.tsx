import { Tooltip as T } from "radix-ui";
import type { ReactNode } from "react";

import { tokenNumber } from "@/lib/tokens";

export function TooltipProvider({ children }: { children: ReactNode }) {
  return <T.Provider delayDuration={tokenNumber("dur-tooltip-delay") || undefined}>{children}</T.Provider>;
}

/** Raised, e2, copy-12; never the only way to see information. */
export function Tooltip({ label, side = "top", children }: { label: ReactNode; side?: "top" | "bottom" | "left" | "right"; children: ReactNode }) {
  return (
    <T.Root>
      <T.Trigger asChild>{children}</T.Trigger>
      <T.Portal>
        <T.Content
          side={side}
          sideOffset={6}
          className="z-(--z-tooltip) rounded-(--radius-sm) border border-border bg-raised px-2 py-1.5 type-copy-12 text-text shadow-e2"
        >
          {label}
        </T.Content>
      </T.Portal>
    </T.Root>
  );
}
